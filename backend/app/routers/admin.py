"""
routers/admin.py
================
Platform admin endpoints, backed by real data. Admins are users whose
verified email is in ADMIN_EMAILS (or who have users.is_admin set).

    GET /api/py/admin/overview   counts and activity for the dashboard cards
    GET /api/py/admin/users      users with their last activity
    GET /api/py/admin/activity   most recent audit events
"""

from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select, text

from app.core.auth import AuthContext, require_admin
from app.core.db import transaction
from app.core.schema import audit_events, conversations, memberships, prompt_runs, users, workspaces

router = APIRouter(prefix="/api/py/admin", tags=["Admin"])


@router.get("/overview")
def overview(ctx: AuthContext = Depends(require_admin)) -> dict:
    day = text("now() - interval '1 day'")
    week = text("now() - interval '7 days'")
    month = text("now() - interval '30 days'")
    with transaction() as conn:
        total_users = conn.execute(select(func.count()).select_from(users)).scalar_one()
        active_7d = conn.execute(select(func.count()).select_from(users).where(users.c.last_seen_at > week)).scalar_one()
        new_7d = conn.execute(select(func.count()).select_from(users).where(users.c.created_at > week)).scalar_one()
        total_workspaces = conn.execute(select(func.count()).select_from(workspaces)).scalar_one()
        conversations_30d = conn.execute(
            select(func.count()).select_from(conversations).where(conversations.c.created_at > month)).scalar_one()
        actions_24h = conn.execute(
            select(func.count()).select_from(audit_events).where(audit_events.c.created_at > day)).scalar_one()
        by_action = conn.execute(
            select(audit_events.c.action, func.count().label("n"))
            .where(audit_events.c.created_at > month)
            .group_by(audit_events.c.action).order_by(func.count().desc()).limit(10)
        ).all()
        llm = conn.execute(
            select(func.count().label("runs"),
                   func.coalesce(func.sum(prompt_runs.c.total_tokens), 0).label("tokens"),
                   func.coalesce(func.sum(prompt_runs.c.estimated_cost_usd), 0).label("cost"),
                   func.avg(prompt_runs.c.latency_ms).label("latency"))
            .where(prompt_runs.c.created_at > month)
        ).one()
    return {
        "users": {"total": total_users, "active_7d": active_7d, "new_7d": new_7d},
        "workspaces": total_workspaces,
        "conversations_30d": conversations_30d,
        "actions_24h": actions_24h,
        "actions_30d_by_type": [{"action": a, "count": n} for a, n in by_action],
        # Only prompt-library runs record tokens and cost so far
        "prompt_runs_30d": {
            "runs": llm.runs, "tokens": int(llm.tokens), "cost_usd": round(float(llm.cost), 4),
            "avg_latency_ms": round(float(llm.latency), 1) if llm.latency is not None else None,
        },
    }


@router.get("/users")
def list_users(q: Optional[str] = None, limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
               ctx: AuthContext = Depends(require_admin)) -> dict:
    month = text("now() - interval '30 days'")
    actions = (select(audit_events.c.user_id, func.count().label("actions_30d"))
               .where(audit_events.c.created_at > month).group_by(audit_events.c.user_id).subquery())
    member_count = (select(memberships.c.user_id, func.count().label("workspaces"))
                    .group_by(memberships.c.user_id).subquery())
    stmt = (
        select(users, func.coalesce(actions.c.actions_30d, 0).label("actions_30d"),
               func.coalesce(member_count.c.workspaces, 0).label("workspaces"))
        .select_from(users.outerjoin(actions, actions.c.user_id == users.c.id)
                          .outerjoin(member_count, member_count.c.user_id == users.c.id))
    )
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(users.c.email.ilike(like), users.c.name.ilike(like), users.c.id == q.strip()))
    with transaction() as conn:
        total = conn.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
        rows = conn.execute(stmt.order_by(users.c.created_at.desc()).limit(limit).offset(offset)).mappings().all()
    return {
        "total": total,
        "items": [{
            "id": r["id"], "email": r["email"], "name": r["name"],
            "email_verified": r["email_verified"], "is_admin": r["is_admin"],
            "created_at": r["created_at"].isoformat(),
            "last_seen_at": r["last_seen_at"].isoformat() if r["last_seen_at"] else None,
            "workspaces": r["workspaces"], "actions_30d": r["actions_30d"],
        } for r in rows],
    }


@router.get("/activity")
def recent_activity(limit: int = Query(50, ge=1, le=200), action: Optional[str] = None,
                    ctx: AuthContext = Depends(require_admin)) -> list:
    stmt = (select(audit_events, users.c.email)
            .select_from(audit_events.outerjoin(users, users.c.id == audit_events.c.user_id)))
    if action:
        stmt = stmt.where(audit_events.c.action == action)
    with transaction() as conn:
        rows = conn.execute(stmt.order_by(audit_events.c.id.desc()).limit(limit)).mappings().all()
    return [{
        "id": r["id"], "action": r["action"], "user_id": r["user_id"], "email": r["email"],
        "workspace_id": str(r["workspace_id"]) if r["workspace_id"] else None,
        "resource_type": r["resource_type"], "resource_id": r["resource_id"],
        "details": r["details"], "created_at": r["created_at"].isoformat(),
    } for r in rows]
