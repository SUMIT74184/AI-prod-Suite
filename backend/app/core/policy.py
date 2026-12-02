"""
core/policy.py
==============
Workspace rules an owner sets in Settings → Parental controls:

  disabled_modules  modules non-owners can't use (the API answers 403)
  blocked_domains   sites never searched, read or imported, for everyone
  daily_ai_limit    AI requests each non-owner may make in any 24 hours (429 after)

Owners are never restricted by the first and last rule, so they can always
change them back. Personal workspaces only have their owner, so in practice the
rules matter in team workspaces.

Module rules are enforced by `guard(...)`, added as a router dependency in
main.py, so every endpoint of a module is covered, including new ones.
"""

import re
from datetime import timedelta
from typing import Any, Dict, Iterable, List, Optional

from fastapi import HTTPException, Request
from sqlalchemy import func, select

from app.core.auth import AuthContext, current_ctx
from app.core.db import transaction
from app.core.schema import audit_events, workspace_policies

MODULES: Dict[str, str] = {
    "research-assistant": "Research Assistant",
    "code-reviewer": "Code Reviewer",
    "web-research-agent": "Web Research",
    "workflow-automation": "Workflows",
    "prompts": "Prompt library",
}
# Audit actions that count as one AI request against daily_ai_limit
AI_ACTIONS = ("chat.message", "code_review.run", "web_research.run", "web_research.followup", "llm.call")

MAX_BLOCKED_DOMAINS = 25      # each one becomes a "-site:" operator in search queries
MAX_DAILY_LIMIT = 10_000
WINDOW = timedelta(hours=24)

_DOMAIN = re.compile(r"^(?=.{1,100}$)[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$")


def defaults() -> Dict[str, Any]:
    return {"disabled_modules": [], "blocked_domains": [], "daily_ai_limit": None,
            "updated_at": None, "updated_by": None}


def get(workspace_id: str) -> Dict[str, Any]:
    with transaction() as conn:
        row = conn.execute(select(workspace_policies)
                           .where(workspace_policies.c.workspace_id == workspace_id)).mappings().first()
    if row is None:
        return defaults()
    return {"disabled_modules": [m for m in row["disabled_modules"] if m in MODULES],
            "blocked_domains": list(row["blocked_domains"]),
            "daily_ai_limit": row["daily_ai_limit"],
            "updated_at": row["updated_at"], "updated_by": row["updated_by"]}


def restricted(ctx: AuthContext) -> bool:
    """Module and limit rules apply to everyone but owners."""
    return ctx.role != "owner"


def ai_requests_last_24h(workspace_id: str, user_id: str) -> int:
    with transaction() as conn:
        return conn.execute(
            select(func.count()).select_from(audit_events)
            .where(audit_events.c.workspace_id == workspace_id, audit_events.c.user_id == user_id,
                   audit_events.c.action.in_(AI_ACTIONS),
                   audit_events.c.created_at > func.now() - WINDOW)
        ).scalar_one()


# ---------------------------------------------------------------------------
# Domains
# ---------------------------------------------------------------------------

def clean_domain(value: str) -> Optional[str]:
    """'https://www.Example.com/x' -> 'example.com'; None if it isn't a domain."""
    d = str(value).strip().lower()
    if "://" in d:
        d = d.split("://", 1)[1]
    d = d.split("/", 1)[0].split("?", 1)[0].split("#", 1)[0].split("@")[-1].split(":", 1)[0]
    d = d.removeprefix("www.").strip(".")
    return d if _DOMAIN.match(d) else None


def host_blocked(host: Optional[str], domains: Iterable[str]) -> bool:
    host = (host or "").lower().removeprefix("www.").strip(".")
    return bool(host) and any(host == d or host.endswith("." + d) for d in domains)


def with_blocked(workspace_id: str, exclude: List[str]) -> List[str]:
    """A search's excluded domains plus the workspace's blocked ones."""
    out = list(exclude)
    for d in get(workspace_id)["blocked_domains"]:
        if d not in out:
            out.append(d)
    return out


# ---------------------------------------------------------------------------
# Router guard
# ---------------------------------------------------------------------------

def guard(module: str, ai: Optional[str] = None, skip: Optional[str] = None):
    """Router dependency for one module.

    ai:   regex on "METHOD /path" for requests that start AI work; checked
          against daily_ai_limit.
    skip: regex on the path for public endpoints with no signed-in user
          (e.g. workflow webhooks), which this guard leaves alone.
    """
    if module not in MODULES:
        raise ValueError(f"unknown module {module}")
    ai_re = re.compile(ai) if ai else None
    skip_re = re.compile(skip) if skip else None

    def dependency(request: Request) -> None:
        path = request.url.path
        if skip_re and skip_re.search(path):
            return
        ctx = current_ctx(request)          # also caches the context for the endpoint's own dependency
        if not restricted(ctx):
            return
        rules = get(ctx.workspace_id)
        if module in rules["disabled_modules"]:
            raise HTTPException(status_code=403,
                                detail=f"{MODULES[module]} is turned off in this workspace. Ask an owner to turn it on.")
        limit = rules["daily_ai_limit"]
        if limit is not None and ai_re and ai_re.search(f"{request.method} {path}"):
            if ai_requests_last_24h(ctx.workspace_id, ctx.user_id) >= limit:
                raise HTTPException(status_code=429,
                                    detail=f"You've used this workspace's limit of {limit} AI requests in 24 hours. "
                                           "It frees up as earlier requests pass the 24-hour mark.")
    return dependency
