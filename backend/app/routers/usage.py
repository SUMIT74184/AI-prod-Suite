"""
routers/usage.py
================
What the current workspace used, for Settings → Usage and Billing.

    GET /api/py/usage?days=30   totals, a per-day series, token counts, limits (any member;
                                the per-member breakdown only for owners)

Counts come from the audit log (every AI request writes one event), plus the
workflow_runs and pr_reviews tables, which also include runs nobody clicked
(schedules, webhooks, GitHub). Token counts exist only where the provider
reports them: Prompt library runs and workflow AI steps.
"""

from datetime import date, datetime, timedelta, timezone
from typing import Dict, List

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import text

from app import config
from app.core import policy
from app.core.auth import AuthContext, require_role
from app.core.db import transaction
from app.core import llm_routing
from app.core.llm_errors import LLMNotConfigured

router = APIRouter(prefix="/api/py/usage", tags=["Usage"])

# Category -> audit actions
AUDIT_CATEGORIES: Dict[str, tuple] = {
    "chat_messages": ("chat.message",),
    "code_reviews": ("code_review.run",),
    "web_research": ("web_research.run", "web_research.followup"),
    "documents": ("documents.ingest_file", "documents.ingest_url", "documents.ingest_youtube"),
    "prompt_runs": ("llm.call",),
}
CATEGORIES = [*AUDIT_CATEGORIES, "workflow_runs", "pr_reviews"]
_ACTION_TO_CATEGORY = {a: c for c, actions in AUDIT_CATEGORIES.items() for a in actions}
MEMBER_ROWS = 20
PERIODS = (7, 30, 90)


def _limits() -> List[dict]:
    from app.routers.code_review import MAX_SNIPPET_BYTES
    from app.routers.workspaces import MAX_MEMBERS, MAX_TEAM_WORKSPACES_PER_USER
    return [
        {"label": "Automatic PR reviews", "value": f"{config.GITHUB_MAX_REVIEWS_PER_HOUR} per hour", "scope": "workspace"},
        {"label": "Workflow runs", "value": f"{config.WORKFLOW_MAX_RUNS_PER_DAY} per day", "scope": "workspace"},
        {"label": "Workflow runs at once", "value": str(config.WORKFLOW_MAX_ACTIVE_RUNS), "scope": "workspace"},
        {"label": "AI steps in one workflow run", "value": str(config.WORKFLOW_MAX_LLM_CALLS_PER_RUN), "scope": "run"},
        {"label": "Emails from workflows", "value": f"{config.WORKFLOW_MAX_EMAILS_PER_DAY} recipients per day", "scope": "workspace"},
        {"label": "Code in one editor review", "value": f"{MAX_SNIPPET_BYTES // 1000} KB", "scope": "review"},
        {"label": "Members and open invites", "value": str(MAX_MEMBERS), "scope": "workspace"},
        {"label": "Team workspaces you can create", "value": str(MAX_TEAM_WORKSPACES_PER_USER), "scope": "person"},
    ]


def _provider(ctx: AuthContext) -> str:
    """What the workspace's default model is (Settings -> AI models)."""
    try:
        return llm_routing.resolve(ctx.workspace_id).describe()
    except LLMNotConfigured:
        return "No model set up yet"


@router.get("")
def get_usage(days: int = Query(30), ctx: AuthContext = Depends(require_role("viewer"))) -> dict:
    if days not in PERIODS:
        raise HTTPException(status_code=422, detail="days must be 7, 30 or 90.")
    today = datetime.now(timezone.utc).date()
    first = today - timedelta(days=days - 1)
    since = datetime.combine(first, datetime.min.time(), tzinfo=timezone.utc)
    p = {"ws": ctx.workspace_id, "since": since}
    actions = list(_ACTION_TO_CATEGORY)

    with transaction() as conn:
        audit_rows = conn.execute(text(
            "SELECT (created_at AT TIME ZONE 'UTC')::date AS day, action, count(*) AS n FROM audit_events "
            "WHERE workspace_id = :ws AND created_at >= :since AND action = ANY(:actions) GROUP BY 1, 2"),
            {**p, "actions": actions}).all()
        run_rows = conn.execute(text(
            "SELECT (created_at AT TIME ZONE 'UTC')::date AS day, status, count(*) AS n FROM workflow_runs "
            "WHERE workspace_id = :ws AND created_at >= :since GROUP BY 1, 2"), p).all()
        pr_rows = conn.execute(text(
            "SELECT (created_at AT TIME ZONE 'UTC')::date AS day, status, count(*) AS n FROM pr_reviews "
            "WHERE workspace_id = :ws AND created_at >= :since GROUP BY 1, 2"), p).all()
        prompt_tokens = conn.execute(text(
            "SELECT count(*), coalesce(sum(input_tokens), 0), coalesce(sum(output_tokens), 0), "
            "coalesce(sum(estimated_cost_usd), 0) FROM prompt_runs WHERE workspace_id = :ws AND created_at >= :since"),
            p).one()
        step_tokens = conn.execute(text(
            "SELECT count(*), "
            "coalesce(sum(CASE WHEN jsonb_typeof(s.meta->'input_tokens') = 'number' THEN (s.meta->>'input_tokens')::bigint END), 0), "
            "coalesce(sum(CASE WHEN jsonb_typeof(s.meta->'output_tokens') = 'number' THEN (s.meta->>'output_tokens')::bigint END), 0) "
            "FROM step_runs s JOIN workflow_runs r ON r.id = s.run_id "
            "WHERE r.workspace_id = :ws AND r.created_at >= :since AND s.meta ? 'input_tokens'"), p).one()
        members = None
        if ctx.has_role("owner"):
            members = [dict(r._mapping) for r in conn.execute(text(
                "SELECT a.user_id, u.name, u.email, count(*) AS requests, max(a.created_at) AS last_active "
                "FROM audit_events a LEFT JOIN users u ON u.id = a.user_id "
                "WHERE a.workspace_id = :ws AND a.created_at >= :since AND a.action = ANY(:actions) "
                "AND a.user_id IS NOT NULL GROUP BY 1, 2, 3 ORDER BY requests DESC LIMIT :lim"),
                {**p, "actions": actions, "lim": MEMBER_ROWS}).all()]

    daily: Dict[date, Dict[str, int]] = {first + timedelta(days=i): {c: 0 for c in CATEGORIES} for i in range(days)}
    totals = {c: 0 for c in CATEGORIES}
    outcomes: Dict[str, Dict[str, int]] = {"workflow_runs": {}, "pr_reviews": {}}

    def add(day: date, category: str, n: int) -> None:
        if day in daily:
            daily[day][category] += n
        totals[category] += n

    for day, action, n in audit_rows:
        add(day, _ACTION_TO_CATEGORY[action], n)
    for key, rows in (("workflow_runs", run_rows), ("pr_reviews", pr_rows)):
        for day, status, n in rows:
            add(day, key, n)
            outcomes[key][status] = outcomes[key].get(status, 0) + n

    rules = policy.get(ctx.workspace_id)
    return {
        "days": days,
        "since": since.isoformat(),
        "provider": _provider(ctx),
        "own_keys": len(llm_routing.list_keys(ctx.workspace_id)),
        "categories": CATEGORIES,
        "totals": totals,
        "daily": [{"date": d.isoformat(), **v} for d, v in sorted(daily.items())],
        "outcomes": outcomes,
        "tokens": {
            "prompt_runs": {"runs": prompt_tokens[0], "input": int(prompt_tokens[1]), "output": int(prompt_tokens[2]),
                            "cost_usd": round(float(prompt_tokens[3]), 4)},
            "workflow_steps": {"steps": step_tokens[0], "input": int(step_tokens[1]), "output": int(step_tokens[2])},
        },
        "members": [{**m, "last_active": m["last_active"].isoformat()} for m in members] if members is not None else None,
        "limits": _limits(),
        "my_daily_ai_limit": rules["daily_ai_limit"] if policy.restricted(ctx) else None,
        "my_ai_requests_24h": policy.ai_requests_last_24h(ctx.workspace_id, ctx.user_id),
    }
