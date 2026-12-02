"""
routers/policy.py
=================
Parental controls for the current workspace (rules in core/policy.py).

    GET /api/py/workspaces/current/policy   the rules, and how they affect the caller (any member)
    PUT /api/py/workspaces/current/policy   replace the rules (owner)
"""

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.core import policy
from app.core.auth import AuthContext, audit, require_role
from app.core.db import transaction
from app.core.schema import workspace_policies, workspaces

router = APIRouter(prefix="/api/py/workspaces/current/policy", tags=["Workspaces"])


def _out(ctx: AuthContext) -> dict:
    rules = policy.get(ctx.workspace_id)
    with transaction() as conn:
        kind = conn.execute(select(workspaces.c.kind).where(workspaces.c.id == ctx.workspace_id)).scalar_one()
    restricted = policy.restricted(ctx)
    return {
        "workspace_kind": kind,
        "can_edit": ctx.has_role("owner"),
        "modules": [{"id": k, "label": v} for k, v in policy.MODULES.items()],
        "disabled_modules": rules["disabled_modules"],
        "blocked_domains": rules["blocked_domains"],
        "daily_ai_limit": rules["daily_ai_limit"],
        "updated_at": rules["updated_at"].isoformat() if rules["updated_at"] else None,
        # How the rules affect the caller
        "applies_to_me": restricted,
        "my_blocked_modules": rules["disabled_modules"] if restricted else [],
        "my_ai_requests_24h": policy.ai_requests_last_24h(ctx.workspace_id, ctx.user_id),
        "max_blocked_domains": policy.MAX_BLOCKED_DOMAINS,
    }


@router.get("")
def get_policy(ctx: AuthContext = Depends(require_role("viewer"))) -> dict:
    return _out(ctx)


class PolicyRequest(BaseModel):
    disabled_modules: List[str] = Field(default_factory=list, max_length=20)
    blocked_domains: List[str] = Field(default_factory=list, max_length=200)
    daily_ai_limit: Optional[int] = None


@router.put("")
def put_policy(req: PolicyRequest, ctx: AuthContext = Depends(require_role("owner"))) -> dict:
    unknown = [m for m in req.disabled_modules if m not in policy.MODULES]
    if unknown:
        raise HTTPException(status_code=400, detail=f"Unknown modules: {', '.join(unknown)}")
    modules = [m for m in policy.MODULES if m in req.disabled_modules]

    domains: List[str] = []
    bad: List[str] = []
    for raw in req.blocked_domains:
        if not str(raw).strip():
            continue
        d = policy.clean_domain(raw)
        if d is None:
            bad.append(str(raw)[:60])
        elif d not in domains:
            domains.append(d)
    if bad:
        raise HTTPException(status_code=400, detail=f"Not a website address: {', '.join(bad[:5])}")
    if len(domains) > policy.MAX_BLOCKED_DOMAINS:
        raise HTTPException(status_code=400, detail=f"Block at most {policy.MAX_BLOCKED_DOMAINS} sites.")

    limit = req.daily_ai_limit
    if limit is not None and not 1 <= limit <= policy.MAX_DAILY_LIMIT:
        raise HTTPException(status_code=400, detail=f"The daily limit must be between 1 and {policy.MAX_DAILY_LIMIT}.")

    values = dict(disabled_modules=modules, blocked_domains=domains, daily_ai_limit=limit,
                  updated_by=ctx.user_id, updated_at=func.now())
    with transaction() as conn:
        conn.execute(pg_insert(workspace_policies).values(workspace_id=ctx.workspace_id, **values)
                     .on_conflict_do_update(index_elements=["workspace_id"], set_=values))
        audit(ctx, "workspace.policy_update", "workspace", ctx.workspace_id,
              {"disabled_modules": modules, "blocked_domains": len(domains), "daily_ai_limit": limit}, conn=conn)
    return _out(ctx)
