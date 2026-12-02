"""
core/api_tokens.py
==================
Personal access tokens, used by the `lumina` command-line tool.

A token acts as its user in one workspace, with that user's current role there:
if the user leaves the workspace or is demoted, the token follows. Tokens never
carry platform-admin rights and cannot create or list other tokens (that needs
a browser session), so a leaked token can't mint more of itself.

Only the SHA-256 hash is stored. The token is shown once, when it is created.

    lum_<43 url-safe characters>
"""

import hashlib
import secrets
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import and_, func, insert, or_, select, update

from app.core.db import transaction
from app.core.schema import api_tokens

PREFIX = "lum_"
MAX_ACTIVE_PER_USER = 20
LAST_USED_WRITE_S = 5 * 60

_last_used: Dict[str, float] = {}
_last_used_lock = threading.Lock()


def looks_like_token(value: str) -> bool:
    return value.startswith(PREFIX) and 30 <= len(value) <= 100


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _hint(token: str) -> str:
    return f"{token[:8]}…{token[-4:]}"


def _active():
    now = func.now()
    return and_(api_tokens.c.revoked_at.is_(None),
                or_(api_tokens.c.expires_at.is_(None), api_tokens.c.expires_at > now))


def _row(r) -> Dict[str, Any]:
    now = datetime.now(timezone.utc)
    return {
        "id": str(r["id"]), "name": r["name"], "hint": r["token_hint"],
        "created_at": r["created_at"].isoformat(),
        "expires_at": r["expires_at"].isoformat() if r["expires_at"] else None,
        "last_used_at": r["last_used_at"].isoformat() if r["last_used_at"] else None,
        "expired": bool(r["expires_at"] and r["expires_at"] <= now),
    }


class TooManyTokens(Exception):
    pass


def create(user_id: str, workspace_id: str, name: str, expires_in_days: Optional[int]) -> Dict[str, Any]:
    """Create a token; the returned dict is the only place the token itself appears."""
    with transaction() as conn:
        active = conn.execute(
            select(func.count()).select_from(api_tokens)
            .where(api_tokens.c.user_id == user_id, api_tokens.c.workspace_id == workspace_id, _active())
        ).scalar_one()
        if active >= MAX_ACTIVE_PER_USER:
            raise TooManyTokens()
        token = PREFIX + secrets.token_urlsafe(32)
        expires = datetime.now(timezone.utc) + timedelta(days=expires_in_days) if expires_in_days else None
        row = conn.execute(
            insert(api_tokens)
            .values(user_id=user_id, workspace_id=workspace_id, name=name, token_hash=hash_token(token),
                    token_hint=_hint(token), expires_at=expires)
            .returning(*api_tokens.c)
        ).mappings().one()
    return {**_row(row), "token": token}


def list_for(user_id: str, workspace_id: str) -> List[Dict[str, Any]]:
    """The user's tokens in this workspace that haven't been revoked (expired ones included)."""
    with transaction() as conn:
        rows = conn.execute(
            select(api_tokens)
            .where(api_tokens.c.user_id == user_id, api_tokens.c.workspace_id == workspace_id,
                   api_tokens.c.revoked_at.is_(None))
            .order_by(api_tokens.c.created_at.desc())
        ).mappings().all()
    return [_row(r) for r in rows]


def revoke(user_id: str, token_id: str) -> bool:
    with transaction() as conn:
        res = conn.execute(
            update(api_tokens)
            .where(api_tokens.c.id == token_id, api_tokens.c.user_id == user_id, api_tokens.c.revoked_at.is_(None))
            .values(revoked_at=func.now())
        )
    return res.rowcount > 0


def lookup(token: str) -> Optional[Dict[str, Any]]:
    """The active token's row (user_id, workspace_id, id), or None. Records when it was last used."""
    with transaction() as conn:
        row = conn.execute(
            select(api_tokens.c.id, api_tokens.c.user_id, api_tokens.c.workspace_id)
            .where(api_tokens.c.token_hash == hash_token(token), _active())
        ).mappings().first()
    if row is None:
        return None
    token_id = str(row["id"])
    now = time.time()
    with _last_used_lock:
        due = now - _last_used.get(token_id, 0) >= LAST_USED_WRITE_S
        if due:
            _last_used[token_id] = now
    if due:
        with transaction() as conn:
            conn.execute(update(api_tokens).where(api_tokens.c.id == token_id).values(last_used_at=func.now()))
    return {"id": token_id, "user_id": row["user_id"], "workspace_id": str(row["workspace_id"])}
