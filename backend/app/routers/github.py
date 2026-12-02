"""
routers/github.py
=================
GitHub App integration: automatic pull request reviews.

    POST   /api/py/github/webhook               GitHub -> us. Verified by HMAC signature, no sign-in.
    GET    /api/py/github/status                is the app configured, linked installations, recent reviews
    POST   /api/py/github/connect               start linking: returns the install / authorize URLs
    POST   /api/py/github/link                  finish linking with the OAuth code from GitHub's redirect
    DELETE /api/py/github/installations/{id}    unlink an installation from the workspace
    GET    /api/py/github/reviews               PR reviews in this workspace

  Creating the GitHub App itself (platform admins, see github/app_setup.py):
    POST   /api/py/github/setup/manifest        manifest + GitHub URL to POST it to
    POST   /api/py/github/setup/complete        exchange GitHub's code for the app's credentials
    POST   /api/py/github/setup/smee            a new smee.io channel for local webhooks
    DELETE /api/py/github/setup                 forget an app created from here

Linking is the security-sensitive part. GitHub's redirect after an install
carries an installation_id that anyone can fake, so it is ignored. Instead
the OAuth `code` is exchanged for the GitHub user's token, and only
installations GitHub says that user can access are linked. A link request is
also only accepted shortly after the same signed-in user clicked Connect, so
a link crafted by someone else can't attach their repos to your workspace.
"""

import json
import logging
import secrets
import threading
import time
from typing import Dict, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app import config
from app.core import crypto
from app.core.auth import AuthContext, audit, require_admin, require_role
from app.core.db import transaction
from app.core.schema import github_installations, pr_reviews
from app.github import app_setup
from app.github import client as gh
from app.github import reviewer

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/py/github", tags=["GitHub"])

REVIEW_ACTIONS = {"opened", "reopened", "ready_for_review", "synchronize"}
TRUSTED_AUTHORS = {"OWNER", "MEMBER", "COLLABORATOR"}
CONNECT_WINDOW_S = 15 * 60


# ---------------------------------------------------------------------------
# Webhook
# ---------------------------------------------------------------------------

def _accepted(**info) -> JSONResponse:
    return JSONResponse(status_code=202, content=info)


@router.post("/webhook")
async def webhook(request: Request) -> JSONResponse:
    app_setup.load()
    if not config.GITHUB_WEBHOOK_SECRET:
        raise HTTPException(status_code=503, detail="GitHub integration is not configured.")
    body = await request.body()
    if not gh.verify_webhook_signature(body, request.headers.get("x-hub-signature-256")):
        raise HTTPException(status_code=401, detail="Invalid signature.")

    event = request.headers.get("x-github-event", "")
    try:
        payload = json.loads(body)
    except ValueError:
        raise HTTPException(status_code=400, detail="Body is not JSON.")

    if event == "ping":
        return JSONResponse({"ok": True})
    if event == "installation":
        return _on_installation(payload)
    if event == "pull_request":
        return _on_pull_request(payload)
    return _accepted(ignored=f"event {event}")


def _on_installation(payload: dict) -> JSONResponse:
    action = payload.get("action")
    inst_id = (payload.get("installation") or {}).get("id")
    with transaction() as conn:
        if action == "deleted":
            conn.execute(delete(github_installations).where(github_installations.c.id == inst_id))
        elif action in ("suspend", "unsuspend"):
            conn.execute(update(github_installations).where(github_installations.c.id == inst_id)
                         .values(suspended=action == "suspend"))
    return _accepted(installation=inst_id, action=action)


def _on_pull_request(payload: dict) -> JSONResponse:
    action = payload.get("action")
    pr = payload.get("pull_request") or {}
    repo = (payload.get("repository") or {}).get("full_name")
    number = pr.get("number")
    inst_id = (payload.get("installation") or {}).get("id")
    if not (repo and number and inst_id):
        return _accepted(ignored="incomplete payload")

    if action == "closed":
        stopped = reviewer.stop_reviews(repo, number, "cancelled")
        return _accepted(cancelled=stopped)
    if action not in REVIEW_ACTIONS:
        return _accepted(ignored=f"action {action}")

    with transaction() as conn:
        inst = conn.execute(select(github_installations).where(github_installations.c.id == inst_id)).mappings().first()
    if inst is None or inst["suspended"]:
        return _accepted(ignored="installation not linked to a workspace")

    skip_reason = _skip_reason(pr, inst["workspace_id"])
    head_sha = pr["head"]["sha"]
    with transaction() as conn:
        review_id = conn.execute(
            pg_insert(pr_reviews).values(
                workspace_id=inst["workspace_id"], installation_id=inst_id, repo=repo, pr_number=number,
                pr_title=pr.get("title"), pr_url=pr.get("html_url"), head_sha=head_sha, trigger=action,
                status="skipped" if skip_reason else "queued", error=skip_reason,
                finished_at=func.now() if skip_reason else None,
            ).on_conflict_do_nothing().returning(pr_reviews.c.id)
        ).scalar_one_or_none()
    if review_id is None:
        return _accepted(ignored="this commit already has a review")  # redelivered webhook
    review_id = str(review_id)
    if skip_reason:
        return _accepted(review_id=review_id, skipped=skip_reason)

    # A newer push replaces any review of an older commit that is still waiting or running
    reviewer.stop_reviews(repo, number, "superseded", keep=review_id)
    reviewer.submit(review_id)
    logger.info("Queued review %s for %s#%s at %s", review_id, repo, number, head_sha[:7])
    return _accepted(review_id=review_id, status="queued")


def _skip_reason(pr: dict, workspace_id) -> Optional[str]:
    if pr.get("draft"):
        return "Draft pull requests are not reviewed."
    head_repo = ((pr.get("head") or {}).get("repo") or {}).get("full_name")
    base_repo = ((pr.get("base") or {}).get("repo") or {}).get("full_name")
    # Anyone can open a PR from a fork on a public repo; don't let strangers spend the budget
    if head_repo != base_repo and pr.get("author_association") not in TRUSTED_AUTHORS:
        return "Pull requests from forks are only reviewed for repository members and collaborators."
    with transaction() as conn:
        recent = conn.execute(
            select(func.count()).select_from(pr_reviews).where(
                pr_reviews.c.workspace_id == workspace_id,
                pr_reviews.c.status.notin_(("skipped",)),
                pr_reviews.c.created_at > text("now() - interval '1 hour'"))
        ).scalar_one()
    if recent >= config.GITHUB_MAX_REVIEWS_PER_HOUR:
        return f"Hourly limit of {config.GITHUB_MAX_REVIEWS_PER_HOUR} reviews reached for this workspace."
    return None


# ---------------------------------------------------------------------------
# Linking installations to a workspace
# ---------------------------------------------------------------------------

_connects: Dict[str, Tuple[float, str, str]] = {}   # user id -> (expires at, state, workspace id)
_connects_lock = threading.Lock()


def _install_url() -> str:
    return f"https://github.com/apps/{config.GITHUB_APP_SLUG}/installations/new"


@router.get("/status")
def status(ctx: AuthContext = Depends(require_role("viewer"))) -> dict:
    app_setup.load()
    with transaction() as conn:
        installs = conn.execute(
            select(github_installations).where(github_installations.c.workspace_id == ctx.workspace_id)
            .order_by(github_installations.c.created_at)
        ).mappings().all()
    return {
        "configured": gh.app_configured() and gh.oauth_configured(),
        "app_slug": config.GITHUB_APP_SLUG or None,
        # Who can create the app from here, and where the current settings came from
        "can_setup": ctx.is_admin and app_setup.source() != "env",
        "app_source": app_setup.source(),
        "app": app_setup.stored_info() if ctx.is_admin else None,
        "encryption_ready": crypto.is_configured(),
        "installations": [{
            "id": i["id"], "account": i["account_login"], "account_type": i["account_type"],
            "suspended": i["suspended"], "linked_at": i["created_at"].isoformat(),
            "settings_url": (f"https://github.com/organizations/{i['account_login']}/settings/installations/{i['id']}"
                             if i["account_type"] == "Organization"
                             else f"https://github.com/settings/installations/{i['id']}"),
        } for i in installs],
        "reviews": list_reviews(limit=20, ctx=ctx),
    }


@router.post("/connect")
def connect(ctx: AuthContext = Depends(require_role("editor"))) -> dict:
    app_setup.load()
    if not (gh.app_configured() and gh.oauth_configured()):
        raise HTTPException(status_code=503, detail="The GitHub App is not configured on the server yet.")
    state = secrets.token_urlsafe(24)
    with _connects_lock:
        _connects[ctx.user_id] = (time.time() + CONNECT_WINDOW_S, state, ctx.workspace_id)
    return {
        # New installation: GitHub asks the user to authorize afterwards and redirects with ?code=
        "install_url": _install_url(),
        # Already installed: authorize only, to link existing installations
        "authorize_url": f"https://github.com/login/oauth/authorize?client_id={config.GITHUB_CLIENT_ID}&state={state}",
    }


class LinkRequest(BaseModel):
    code: str
    state: Optional[str] = None


@router.post("/link")
def link(req: LinkRequest, ctx: AuthContext = Depends(require_role("editor"))) -> dict:
    with _connects_lock:
        pending = _connects.pop(ctx.user_id, None)
    if pending is None or pending[0] < time.time() or pending[2] != ctx.workspace_id:
        raise HTTPException(status_code=400, detail="This GitHub link has expired. Click Connect GitHub again.")
    # GitHub only sends state back on the authorize-only path; when it does, it must match
    if req.state is not None and not secrets.compare_digest(req.state, pending[1]):
        raise HTTPException(status_code=400, detail="This GitHub link doesn't match your request. Click Connect GitHub again.")

    try:
        token = gh.exchange_oauth_code(req.code)
        installs = gh.user_installations(token)
    except gh.GitHubError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    linked, elsewhere = [], []
    with transaction() as conn:
        for inst in installs:
            account = inst.get("account") or {}
            row = conn.execute(
                pg_insert(github_installations).values(
                    id=inst["id"], workspace_id=ctx.workspace_id, account_login=account.get("login", "?"),
                    account_type=account.get("type"), suspended=bool(inst.get("suspended_at")),
                    linked_by=ctx.user_id,
                ).on_conflict_do_nothing().returning(github_installations.c.id)
            ).first()
            owner = conn.execute(select(github_installations.c.workspace_id)
                                 .where(github_installations.c.id == inst["id"])).scalar_one()
            if row is not None:
                linked.append(account.get("login"))
                audit(ctx, "github.link", "github_installation", inst["id"], {"account": account.get("login")}, conn=conn)
            elif str(owner) != ctx.workspace_id:
                # Already linked to another workspace: never move it silently
                elsewhere.append(account.get("login"))
    return {"linked": linked, "already_linked_elsewhere": elsewhere, "found": len(installs)}


@router.delete("/installations/{installation_id}")
def unlink(installation_id: int, ctx: AuthContext = Depends(require_role("owner"))) -> dict:
    with transaction() as conn:
        deleted = conn.execute(
            delete(github_installations)
            .where(github_installations.c.id == installation_id, github_installations.c.workspace_id == ctx.workspace_id)
            .returning(github_installations.c.account_login)
        ).scalar_one_or_none()
        if deleted is None:
            raise HTTPException(status_code=404, detail="Installation not found.")
        audit(ctx, "github.unlink", "github_installation", installation_id, {"account": deleted}, conn=conn)
    return {"status": "unlinked", "note": "To stop GitHub sending events, uninstall the app on GitHub too."}


@router.get("/reviews")
def list_reviews(limit: int = Query(50, ge=1, le=200),
                 ctx: AuthContext = Depends(require_role("viewer"))) -> list:
    with transaction() as conn:
        rows = conn.execute(
            select(pr_reviews).where(pr_reviews.c.workspace_id == ctx.workspace_id)
            .order_by(pr_reviews.c.created_at.desc()).limit(limit)
        ).mappings().all()
    return [{
        "id": str(r["id"]), "repo": r["repo"], "pr_number": r["pr_number"], "pr_title": r["pr_title"],
        "pr_url": r["pr_url"], "head_sha": r["head_sha"], "trigger": r["trigger"], "status": r["status"],
        "health_score": r["health_score"], "findings": len(r["findings"] or []),
        "files_reviewed": r["files_reviewed"], "inline_comments": r["inline_comments"],
        "github_review_url": r["github_review_url"], "error": r["error"],
        "created_at": r["created_at"].isoformat(),
        "finished_at": r["finished_at"].isoformat() if r["finished_at"] else None,
    } for r in rows]


# ---------------------------------------------------------------------------
# Creating the GitHub App from the app (platform admins)
# ---------------------------------------------------------------------------

SETUP_WINDOW_S = 60 * 60          # GitHub's manifest code is valid for an hour
_setups: Dict[str, Tuple[str, float, str]] = {}    # state -> (user id, expiry, webhook url)
_setups_lock = threading.Lock()


def _setup_allowed() -> None:
    if app_setup.source() == "env":
        raise HTTPException(status_code=409, detail="The GitHub App is configured with GITHUB_* variables in "
                                                    "backend/.env. Remove them to manage the app from here.")
    if not crypto.is_configured():
        raise HTTPException(status_code=503, detail="Set SECRETS_ENCRYPTION_KEY in backend/.env first: the "
                                                    "app's private key is stored encrypted.")


class ManifestRequest(BaseModel):
    name: str
    webhook_url: str
    public: bool = False
    organization: Optional[str] = None


@router.post("/setup/manifest")
def setup_manifest(req: ManifestRequest, ctx: AuthContext = Depends(require_admin)) -> dict:
    _setup_allowed()
    try:
        built = app_setup.build_manifest(req.name, req.webhook_url, req.public, req.organization)
    except app_setup.SetupError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    state = secrets.token_urlsafe(24)
    now = time.time()
    with _setups_lock:
        for stale in [k for k, v in _setups.items() if v[1] < now]:
            del _setups[stale]
        _setups[state] = (ctx.user_id, now + SETUP_WINDOW_S, built["manifest"]["hook_attributes"]["url"])
    audit(ctx, "github.app_setup_start", details={"name": req.name, "organization": req.organization or None})
    return {"post_url": f"{built['post_url']}?state={state}", "manifest": json.dumps(built["manifest"]),
            "state": state}


class CompleteRequest(BaseModel):
    code: str
    state: str


@router.post("/setup/complete")
def setup_complete(req: CompleteRequest, ctx: AuthContext = Depends(require_admin)) -> dict:
    _setup_allowed()
    with _setups_lock:
        pending = _setups.pop(req.state, None)
    if pending is None or pending[0] != ctx.user_id or pending[1] < time.time():
        raise HTTPException(status_code=400, detail="This setup link has expired or wasn't started by you. "
                                                    "Start the GitHub App setup again.")
    try:
        data = app_setup.convert(req.code)
    except app_setup.SetupError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except gh.GitHubError as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    info = app_setup.save(data, pending[2], ctx.user_id)
    audit(ctx, "github.app_setup", "github_app", info.get("app_id"), {"slug": info.get("slug"), "owner": info.get("owner")})
    logger.info("GitHub App %s created from the app by %s", info.get("slug"), ctx.user_id)
    return info


@router.post("/setup/smee")
def setup_smee(ctx: AuthContext = Depends(require_admin)) -> dict:
    try:
        return {"url": app_setup.new_smee_channel()}
    except gh.GitHubError as exc:
        raise HTTPException(status_code=502, detail=str(exc))


@router.delete("/setup")
def setup_forget(ctx: AuthContext = Depends(require_admin)) -> dict:
    if app_setup.source() != "app":
        raise HTTPException(status_code=404, detail="No GitHub App was set up from here.")
    info = app_setup.stored_info() or {}
    app_setup.forget()
    audit(ctx, "github.app_forget", "github_app", info.get("app_id"), {"slug": info.get("slug")})
    return {"status": "forgotten",
            "note": "The app still exists on GitHub. Delete it in its GitHub settings if you no longer need it."}
