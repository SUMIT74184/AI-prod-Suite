"""
routers/web_research.py
========================
FastAPI router for the Web Research Agent.

Endpoints:
    GET  /api/py/web-research/stream?query=...&mode=...&depth=...      (SSE)
        Runs the agent and streams progress. Options:
            mode             auto | general | paper | compare | news | explain
            depth            quick | standard | deep
            time_range       any | day | week | month | year
            include_domains  comma-separated, e.g. "arxiv.org,nature.com"
            exclude_domains  comma-separated
            academic         true → also search OpenAlex / arXiv / Semantic Scholar
        Events: start, plan, search, read, analyze, write_report, progress,
                report_delta, complete, error. Closing the connection stops the run.

    POST /api/py/web-research/run        same options in a JSON body; blocking.

    POST /api/py/web-research/followup   { question, session_id? | run_id?, search_web? }
        Answers a follow-up question from the sources of an earlier run.

    GET  /api/py/web-research/capabilities   which search providers are configured.
"""

import asyncio
import json
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.core import llm_routing
from app.core.auth import AuthContext, audit, require_role
from app.core.database import claim_or_404, get_session, save_exchange
from app.notifications import service as notifications
from app.core import policy
from app.web_research_agent import ResearchOptions, answer_followup, run_agent, stream_agent
from app.web_research_agent.config import DEPTHS, TIME_RANGES
from app.web_research_agent.modes import MODES
from app.web_research_agent.tools import configured_providers
from app.web_research_agent.tools.common import TTLCache

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/py/web-research", tags=["Web Research Agent"])

MAX_QUERY_CHARS = 2000
# Evidence of recent runs, so follow-ups don't need a database round trip (or a saved session)
_runs = TTLCache(maxsize=200, ttl=3 * 3600)
# One shared pool: each research run occupies one thread for its whole duration
_executor = ThreadPoolExecutor(max_workers=16, thread_name_prefix="web-research")


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------

class WebResearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=MAX_QUERY_CHARS)
    mode: str = "auto"
    depth: str = "standard"
    time_range: str = "any"
    include_domains: List[str] = []
    exclude_domains: List[str] = []
    academic: bool = False


class WebResearchResponse(BaseModel):
    run_id: str
    title: str
    mode: str
    report: str
    sources: list
    further_reading: list
    sub_queries: list
    analysis: str                      # synthesis text (kept as a string for older clients)
    key_points: list
    suggested_questions: list
    warnings: list
    stats: dict
    iteration: int
    error: Optional[str] = None


class FollowupRequest(BaseModel):
    question: str = Field(min_length=1, max_length=MAX_QUERY_CHARS)
    session_id: Optional[str] = None
    run_id: Optional[str] = None
    search_web: bool = False


def _remember(ctx: AuthContext, payload: Dict[str, Any]) -> None:
    if payload.get("run_id"):
        _runs.put((ctx.workspace_id, payload["run_id"]), {
            "query": payload.get("query", ""), "options": payload.get("options", {}),
            "evidence": payload.get("evidence", []), "history": [],
        })


def _client_payload(payload: Dict[str, Any]) -> Dict[str, Any]:
    """The result without the bulky evidence text (kept server-side)."""
    return {k: v for k, v in payload.items() if k != "evidence"}


# ---------------------------------------------------------------------------
# Capabilities
# ---------------------------------------------------------------------------

@router.get("/capabilities")
def capabilities(ctx: AuthContext = Depends(require_role("viewer"))) -> Dict[str, Any]:
    providers = configured_providers()
    return {
        "providers": providers,
        "reliable_search": any(p in providers for p in ("tavily", "brave", "searxng")),
        "modes": [{"id": m.id, "label": m.label, "reader": m.reader} for m in MODES.values()],
        "depths": list(DEPTHS),
        "time_ranges": list(TIME_RANGES),
    }


# ---------------------------------------------------------------------------
# Blocking run
# ---------------------------------------------------------------------------

@router.post("/run", response_model=WebResearchResponse)
def run_web_research(request: WebResearchRequest,
                     ctx: AuthContext = Depends(require_role("editor"))) -> WebResearchResponse:
    options = ResearchOptions.build(request.mode, request.depth, request.time_range,
                                    request.include_domains, request.exclude_domains, request.academic)
    options.exclude_domains = policy.with_blocked(ctx.workspace_id, options.exclude_domains)
    audit(ctx, "web_research.run", details={"query": request.query[:200], "mode": options.mode})
    with llm_routing.scope(ctx.workspace_id, "web-research-agent"):
        payload = run_agent(request.query, options)
    _remember(ctx, payload)
    if payload.get("report") and not payload.get("error"):
        notifications.web_research_finished(ctx.workspace_id, request.query, len(payload.get("sources") or []),
                                            ctx.name or ctx.email, None)
    analysis = payload.get("analysis") or {}
    return WebResearchResponse(
        run_id=payload["run_id"], title=payload.get("title", ""), mode=payload.get("mode", ""),
        report=payload.get("report", ""), sources=payload.get("sources", []),
        further_reading=payload.get("further_reading", []), sub_queries=payload.get("sub_queries", []),
        analysis=analysis.get("synthesis") or "", key_points=analysis.get("key_points") or [],
        suggested_questions=payload.get("suggested_questions", []), warnings=payload.get("warnings", []),
        stats=payload.get("stats", {}), iteration=payload.get("iteration", 0), error=payload.get("error"),
    )


# ---------------------------------------------------------------------------
# SSE streaming
# ---------------------------------------------------------------------------

@router.get("/stream")
async def stream_web_research(
    query: str,
    session_id: Optional[str] = None,
    module: str = "web-research-agent",
    mode: str = "auto",
    depth: str = "standard",
    time_range: str = "any",
    include_domains: str = "",
    exclude_domains: str = "",
    academic: bool = False,
    ctx: AuthContext = Depends(require_role("editor")),
) -> StreamingResponse:
    query = query.strip()
    if not query or len(query) > MAX_QUERY_CHARS:
        raise HTTPException(status_code=422, detail=f"Query must be 1–{MAX_QUERY_CHARS} characters.")
    options = ResearchOptions.build(mode, depth, time_range, include_domains, exclude_domains, academic)
    options.exclude_domains = policy.with_blocked(ctx.workspace_id, options.exclude_domains)
    title = query[:40] + ("..." if len(query) > 40 else "")
    if session_id:
        claim_or_404(ctx, session_id, title, module)
    audit(ctx, "web_research.run", "conversation", session_id, {"query": query[:200], "mode": options.mode,
                                                                 "depth": options.depth})

    async def event_generator():
        q: asyncio.Queue = asyncio.Queue()
        loop = asyncio.get_running_loop()
        cancel = threading.Event()
        final: Dict[str, Any] = {}

        def put(item: Any) -> None:
            loop.call_soon_threadsafe(q.put_nowait, item)

        def worker() -> None:
            try:
                # The workspace's model and key, for the LLM calls on this thread
                with llm_routing.scope(ctx.workspace_id, "web-research-agent"):
                    for update in stream_agent(query, options, cancel):
                        if update.get("status") == "complete":
                            final.update(update["data"])
                            update = {**update, "data": _client_payload(update["data"])}
                        put(update)
                put(None)
            except Exception as exc:
                put(exc)

        loop.run_in_executor(_executor, worker)
        yield ": ping\n\n"   # flush headers immediately

        try:
            while True:
                try:
                    item = await asyncio.wait_for(q.get(), timeout=15.0)
                except asyncio.TimeoutError:
                    yield ": ping\n\n"   # keep proxies from closing an idle stream
                    continue

                if item is None:
                    if final:
                        _remember(ctx, final)
                        if session_id:
                            try:
                                # Full payload incl. evidence, so the page and follow-ups can be rebuilt later
                                save_exchange(ctx, session_id, title, module, query, json.dumps(final))
                            except Exception as exc:
                                logger.error("Failed to persist web research: %s", exc)
                        if final.get("report") and not final.get("error"):
                            notifications.web_research_finished(
                                ctx.workspace_id, query, len(final.get("sources") or []),
                                ctx.name or ctx.email, session_id)
                    break
                if isinstance(item, Exception):
                    yield f"data: {json.dumps({'status': 'error', 'message': str(item), 'data': {}})}\n\n"
                    break
                yield f"data: {json.dumps(item, default=str)}\n\n"
        finally:
            # Client disconnected or stream ended: stop the agent if it is still running
            cancel.set()

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-transform", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
    )


# ---------------------------------------------------------------------------
# Follow-up questions
# ---------------------------------------------------------------------------

def _load_session_run(ctx: AuthContext, session_id: str) -> Optional[Dict[str, Any]]:
    """Rebuild a run's evidence and follow-up history from a saved conversation."""
    data = get_session(ctx, session_id)
    if not data:
        return None
    run: Optional[Dict[str, Any]] = None
    pending_q: Optional[str] = None
    history: List[Tuple[str, str]] = []
    for m in data["messages"]:
        if m["role"] == "user":
            pending_q = m["content"]
            continue
        try:
            content = json.loads(m["content"])
        except (json.JSONDecodeError, TypeError):
            continue
        if not isinstance(content, dict):
            continue
        if content.get("type") == "followup" and run is not None:
            run["evidence"] += content.get("new_evidence") or []
            history.append((pending_q or "", content.get("answer", "")))
        elif run is None:
            run = {"query": content.get("query") or pending_q or "", "options": content.get("options") or {},
                   "evidence": list(content.get("evidence") or [])}
    if run is not None:
        run["history"] = history
    return run


@router.post("/followup")
def followup(request: FollowupRequest, ctx: AuthContext = Depends(require_role("editor"))) -> Dict[str, Any]:
    run = _runs.get((ctx.workspace_id, request.run_id)) if request.run_id else None
    if run is None and request.session_id:
        run = _load_session_run(ctx, request.session_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Research run not found. Run the research again.")
    if not run.get("evidence") and not request.search_web:
        raise HTTPException(status_code=409, detail="This report has no saved sources (it was made with an older "
                                                    "version). Ask with web search on, or run the research again.")
    audit(ctx, "web_research.followup", "conversation", request.session_id, {"question": request.question[:200]})

    o = run.get("options") or {}
    options = ResearchOptions.build(o.get("mode", "auto"), o.get("depth", "standard"), o.get("time_range", "any"),
                                    o.get("include_domains"), o.get("exclude_domains"), o.get("academic", False))
    options.exclude_domains = policy.with_blocked(ctx.workspace_id, options.exclude_domains)
    route = llm_routing.resolve(ctx.workspace_id, "web-research-agent")   # 409 if the workspace has no model
    try:
        with llm_routing.use(route):
            result = answer_followup(request.question, run["evidence"], research_query=run.get("query", ""),
                                     history=run.get("history", []), options=options, search_web=request.search_web)
    except Exception as exc:
        logger.error("Follow-up failed: %s", exc)
        raise HTTPException(status_code=502, detail=f"Could not answer: {exc}")

    # Grow the run's evidence so later follow-ups can cite the newly read sources
    run["evidence"] = run["evidence"] + result["new_evidence"]
    run["history"] = list(run.get("history", [])) + [(request.question, result["answer"])]
    if request.run_id:
        _runs.put((ctx.workspace_id, request.run_id), run)
    if request.session_id:
        try:
            save_exchange(ctx, request.session_id, request.question[:40], "web-research-agent", request.question,
                          json.dumps({"type": "followup", **result}))
        except Exception as exc:
            logger.error("Failed to persist follow-up: %s", exc)
    return {k: v for k, v in result.items() if k != "new_evidence"}
