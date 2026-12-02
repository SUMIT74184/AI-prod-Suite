"""
core/auth.py
============
Who is calling, and in which workspace.

Every request must carry a Clerk session token, either as
`Authorization: Bearer <token>` or, for same-origin requests through the
Next.js rewrite (EventSource cannot set headers), as Clerk's `__session`
cookie. The token is verified against Clerk's public keys; the backend never
trusts a user id sent in a body or query string.

The `lumina` CLI sends a personal access token instead (`Authorization: Bearer
lum_…`, see core/api_tokens.py). It acts as its user in the one workspace it was
made for, with the user's current role there, and never with admin rights.

On a user's first request we store them in `users` and create their personal
workspace. The workspace for a request is the personal one, or the one named
in the `X-Workspace-Id` header if the user is a member of it.

Usage in a route:

    @router.post("/things")
    def create_thing(ctx: AuthContext = Depends(require_role("editor"))): ...
"""

import base64
import logging
import re
import threading
import time
import uuid
from dataclasses import dataclass
from typing import Any, Callable, Dict, Optional, Tuple

import httpx
import jwt
from fastapi import Depends, HTTPException, Request
from sqlalchemy import func, insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import Connection

from app.config import ADMIN_EMAILS, CLERK_AUTHORIZED_PARTIES, CLERK_PUBLISHABLE_KEY, CLERK_SECRET_KEY
from app.core import api_tokens
from app.core.db import transaction
from app.core.schema import audit_events, memberships, users, workspaces

logger = logging.getLogger(__name__)

ROLE_RANK = {"viewer": 0, "reviewer": 1, "editor": 2, "owner": 3}
_USER_ID = re.compile(r"^user_[A-Za-z0-9]{10,64}$")
LAST_SEEN_WRITE_S = 10 * 60          # write last_seen_at at most this often per user
PROFILE_REFRESH_S = 24 * 60 * 60     # re-read email and name from Clerk this often


# ---------------------------------------------------------------------------
# Token verification
# ---------------------------------------------------------------------------

def issuer_from_publishable_key(key: str) -> str:
    """Clerk publishable keys are pk_<env>_<base64 of '<frontend api host>$'>."""
    try:
        encoded = key.split("_", 2)[2]
        host = base64.b64decode(encoded + "=" * (-len(encoded) % 4)).decode().rstrip("$")
    except Exception as exc:
        raise RuntimeError("CLERK_PUBLISHABLE_KEY is not a valid Clerk publishable key") from exc
    if not host or "/" in host:
        raise RuntimeError("CLERK_PUBLISHABLE_KEY is not a valid Clerk publishable key")
    return f"https://{host}"


class _Verifier:
    """Holds the issuer and the cached public keys. Tests swap it with configure()."""

    def __init__(self) -> None:
        self.issuer: Optional[str] = None
        self.jwks: Optional[jwt.PyJWKClient] = None
        if CLERK_PUBLISHABLE_KEY:
            self.configure(issuer_from_publishable_key(CLERK_PUBLISHABLE_KEY))
        else:
            logger.warning("CLERK_PUBLISHABLE_KEY is not set: every API request will be refused with 503")

    def configure(self, issuer: str, jwks: Optional[jwt.PyJWKClient] = None) -> None:
        self.issuer = issuer
        self.jwks = jwks or jwt.PyJWKClient(f"{issuer}/.well-known/jwks.json", cache_keys=True, lifespan=3600, timeout=5)


verifier = _Verifier()


def verify_token(token: str) -> Dict[str, Any]:
    if verifier.jwks is None:
        raise HTTPException(status_code=503, detail="Sign-in is not configured on the server.")
    try:
        key = verifier.jwks.get_signing_key_from_jwt(token).key
        claims = jwt.decode(
            token, key, algorithms=["RS256"], issuer=verifier.issuer, leeway=5,
            options={"require": ["exp", "iat", "sub", "iss"]},
        )
    except jwt.PyJWKClientConnectionError as exc:
        logger.error("Could not fetch Clerk signing keys: %s", exc)
        raise HTTPException(status_code=503, detail="Could not verify sign-in right now. Please try again.")
    except (jwt.InvalidTokenError, jwt.PyJWKClientError) as exc:
        raise HTTPException(status_code=401, detail="Your session is invalid or has expired. Please sign in again.") from exc

    azp = claims.get("azp")
    if azp and CLERK_AUTHORIZED_PARTIES and azp not in CLERK_AUTHORIZED_PARTIES:
        raise HTTPException(status_code=401, detail="This session was not issued for this site.")
    if not _USER_ID.match(str(claims["sub"])):
        raise HTTPException(status_code=401, detail="Your session is invalid. Please sign in again.")
    return claims


def _token_from_request(request: Request) -> Optional[str]:
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        return header[7:].strip() or None
    return request.cookies.get("__session") or None


# ---------------------------------------------------------------------------
# Users and personal workspaces
# ---------------------------------------------------------------------------

def _fetch_clerk_profile(user_id: str) -> Tuple[Optional[str], bool, Optional[str]]:
    """(email, email_verified, display name) from Clerk's Backend API; empty if unavailable."""
    if not CLERK_SECRET_KEY:
        return None, False, None
    try:
        res = httpx.get(
            f"https://api.clerk.com/v1/users/{user_id}",
            headers={"Authorization": f"Bearer {CLERK_SECRET_KEY}"},
            timeout=5,
        )
        res.raise_for_status()
        data = res.json()
    except Exception as exc:
        logger.warning("Could not read Clerk profile for %s: %s", user_id, exc)
        return None, False, None

    primary = next((e for e in data.get("email_addresses") or []
                    if e.get("id") == data.get("primary_email_address_id")), None)
    email = primary.get("email_address") if primary else None
    verified = bool(primary and (primary.get("verification") or {}).get("status") == "verified")
    name = " ".join(p for p in (data.get("first_name"), data.get("last_name")) if p) \
        or data.get("username") or (email.split("@")[0] if email else None)
    return email, verified, name


_last_seen: Dict[str, float] = {}
_last_seen_lock = threading.Lock()


def _ensure_user(user_id: str) -> Dict[str, Any]:
    """Return the user's row, creating the user and their personal workspace on first sight."""
    with transaction() as conn:
        row = conn.execute(select(users).where(users.c.id == user_id)).mappings().first()
    if row is not None:
        _touch(user_id, row)
        return dict(row)

    email, verified, name = _fetch_clerk_profile(user_id)
    with transaction() as conn:
        created = conn.execute(
            pg_insert(users)
            .values(id=user_id, email=email, email_verified=verified, name=name, last_seen_at=func.now())
            .on_conflict_do_nothing()
            .returning(users.c.id)
        ).first()
        if created:
            # Only the request that inserted the user creates the workspace, so a burst
            # of first requests can't create several personal workspaces.
            ws_id = conn.execute(
                insert(workspaces)
                .values(name=f"{name}'s workspace" if name else "Personal workspace",
                        kind="personal", created_by=user_id)
                .returning(workspaces.c.id)
            ).scalar_one()
            conn.execute(insert(memberships).values(workspace_id=ws_id, user_id=user_id, role="owner"))
            conn.execute(insert(audit_events).values(
                workspace_id=ws_id, user_id=user_id, action="user.created",
                resource_type="user", resource_id=user_id, details={}))
            logger.info("Created user %s with personal workspace %s", user_id, ws_id)
        row = conn.execute(select(users).where(users.c.id == user_id)).mappings().one()
    return dict(row)


def _touch(user_id: str, row) -> None:
    """Update last_seen_at now and then, and refresh the profile once a day."""
    now = time.time()
    with _last_seen_lock:
        if now - _last_seen.get(user_id, 0) < LAST_SEEN_WRITE_S:
            return
        _last_seen[user_id] = now

    values: Dict[str, Any] = {"last_seen_at": func.now()}
    last = row["last_seen_at"]
    if last is None or now - last.timestamp() > PROFILE_REFRESH_S or row["email"] is None:
        email, verified, name = _fetch_clerk_profile(user_id)
        if email:
            values.update(email=email, email_verified=verified, name=name or row["name"])
    with transaction() as conn:
        conn.execute(update(users).where(users.c.id == user_id).values(**values))


def _is_admin(user: Dict[str, Any]) -> bool:
    if user.get("is_admin"):
        return True
    email = (user.get("email") or "").lower()
    return bool(email and user.get("email_verified") and email in ADMIN_EMAILS)


# ---------------------------------------------------------------------------
# Request context
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class AuthContext:
    user_id: str
    workspace_id: str
    role: str
    is_admin: bool
    email: Optional[str] = None
    name: Optional[str] = None
    token_id: Optional[str] = None     # set when the caller used a personal access token (the CLI)

    def has_role(self, role: str) -> bool:
        return ROLE_RANK[self.role] >= ROLE_RANK[role]


def _resolve_workspace(user_id: str, requested: Optional[str]) -> Tuple[str, str]:
    """(workspace_id, role) for the requested workspace, or the user's personal one."""
    q = select(memberships.c.workspace_id, memberships.c.role).where(memberships.c.user_id == user_id)
    if requested:
        try:
            uuid.UUID(requested)
        except ValueError:
            raise HTTPException(status_code=400, detail="X-Workspace-Id is not a valid workspace id.")
        q = q.where(memberships.c.workspace_id == requested)
    else:
        q = (q.join(workspaces, workspaces.c.id == memberships.c.workspace_id)
              .where(workspaces.c.kind == "personal")
              .order_by(memberships.c.created_at))
    with transaction() as conn:
        row = conn.execute(q).first()
    if row is None:
        # Same answer whether the workspace doesn't exist or isn't theirs
        raise HTTPException(status_code=404, detail="Workspace not found.")
    return str(row.workspace_id), row.role


# What an access token may call: the CLI's own needs and nothing else, so a leaked
# token (even an owner's) can't manage members, keys, billing or other modules.
_TOKEN_ALLOWED = [
    ("GET", re.compile(r"^/api/py/me$")),
    ("GET", re.compile(r"^/api/py/workspaces/current$")),
    ("POST", re.compile(r"^/api/v1/review/(cli|tool_result)$")),
    ("GET", re.compile(r"^/api/v1/review/(history|history/[^/]+|status)$")),
    ("DELETE", re.compile(r"^/api/py/tokens/current$")),
]


def _token_may_call(method: str, path: str) -> bool:
    return any(method == m and rx.match(path) for m, rx in _TOKEN_ALLOWED)


def _ctx_from_api_token(token: str, requested_workspace: Optional[str]) -> AuthContext:
    found = api_tokens.lookup(token)
    if found is None:
        raise HTTPException(status_code=401, detail="This access token is invalid, expired or revoked. "
                                                    "Run `lumina login` with a new token.")
    if requested_workspace and requested_workspace != found["workspace_id"]:
        raise HTTPException(status_code=403, detail="This access token is for a different workspace.")
    with transaction() as conn:
        user = conn.execute(select(users).where(users.c.id == found["user_id"])).mappings().first()
    if user is None:
        raise HTTPException(status_code=401, detail="This access token's user no longer exists.")
    try:
        workspace_id, role = _resolve_workspace(found["user_id"], found["workspace_id"])
    except HTTPException:
        raise HTTPException(status_code=401, detail="You are no longer a member of this token's workspace.")
    _touch(found["user_id"], user)
    return AuthContext(user_id=found["user_id"], workspace_id=workspace_id, role=role, is_admin=False,
                       email=user.get("email"), name=user.get("name"), token_id=found["id"])


def current_ctx(request: Request) -> AuthContext:
    """FastAPI dependency: the verified caller and their workspace. 401 if not signed in."""
    cached = getattr(request.state, "auth", None)
    if isinstance(cached, AuthContext):
        return cached                      # already resolved for this request (e.g. by a router guard)
    header = request.headers.get("authorization", "")
    bearer = header[7:].strip() if header.lower().startswith("bearer ") else ""
    if bearer and api_tokens.looks_like_token(bearer):
        if not _token_may_call(request.method, request.url.path):
            raise HTTPException(status_code=403, detail="Access tokens can only be used by the lumina CLI "
                                                        "for code reviews.")
        ctx = _ctx_from_api_token(bearer, request.headers.get("x-workspace-id"))
        request.state.auth = ctx
        return ctx
    token = _token_from_request(request)
    if not token:
        raise HTTPException(status_code=401, detail="Please sign in.")
    claims = verify_token(token)
    user = _ensure_user(claims["sub"])
    workspace_id, role = _resolve_workspace(user["id"], request.headers.get("x-workspace-id"))
    ctx = AuthContext(user_id=user["id"], workspace_id=workspace_id, role=role,
                      is_admin=_is_admin(user), email=user.get("email"), name=user.get("name"))
    request.state.auth = ctx
    return ctx


def require_role(role: str) -> Callable[..., AuthContext]:
    """Dependency factory: the caller must have at least `role` in the workspace."""
    if role not in ROLE_RANK:
        raise ValueError(f"unknown role {role}")

    def dependency(ctx: AuthContext = Depends(current_ctx)) -> AuthContext:
        if not ctx.has_role(role):
            raise HTTPException(status_code=403, detail=f"This needs the {role} role in this workspace.")
        return ctx
    return dependency


def require_session(ctx: AuthContext = Depends(current_ctx)) -> AuthContext:
    """The caller must be signed in through the website, not using an access token."""
    if ctx.token_id:
        raise HTTPException(status_code=403, detail="Access tokens can't do this; sign in on the website.")
    return ctx


def require_admin(ctx: AuthContext = Depends(current_ctx)) -> AuthContext:
    if not ctx.is_admin:
        raise HTTPException(status_code=403, detail="Admins only.")
    return ctx


# ---------------------------------------------------------------------------
# Audit log
# ---------------------------------------------------------------------------

def audit(ctx: Optional[AuthContext], action: str, resource_type: Optional[str] = None,
          resource_id: Optional[str] = None, details: Optional[Dict[str, Any]] = None,
          conn: Optional[Connection] = None) -> None:
    """Append an audit event. Pass `conn` to write it in the caller's transaction."""
    values = dict(
        workspace_id=ctx.workspace_id if ctx else None,
        user_id=ctx.user_id if ctx else None,
        action=action, resource_type=resource_type,
        resource_id=str(resource_id) if resource_id is not None else None,
        details=details or {},
    )
    if conn is not None:
        conn.execute(insert(audit_events).values(**values))
        return
    try:
        with transaction() as c:
            c.execute(insert(audit_events).values(**values))
    except Exception as exc:
        # Never fail the user's request because the audit write failed, but make it loud
        logger.error("Audit write failed for %s: %s", action, exc)
