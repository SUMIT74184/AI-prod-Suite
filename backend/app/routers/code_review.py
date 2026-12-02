"""
routers/code_review.py
========================
FastAPI router for the LangGraph Code Review Agent.

Endpoints:
    POST /api/py/code-review/run
        Body:    { "code": "..." }
        Returns: Full review result (blocking)

    POST /api/py/code-review/jobs
        Body:    { "code": "...", "session_id": "...", "module": "..." }
        Returns: { "job_id": "..." }

    GET  /api/py/code-review/jobs/{job_id}/stream
        Returns: Server-Sent Events (SSE) stream
        Each event: data: {"status": "...", "message": "...", "data": {...}}

    POST /api/py/code-review/repo-jobs
        Body:    { "url": "...", "token": "...", "session_id": "...", ... }
        Returns: { "job_id": "..." }

    GET  /api/py/code-review/repo-jobs/{job_id}/stream
        Clones the repo and streams the review the same way.

The code travels in the POST body, not the URL: URL encoding makes code about
3x longer, and servers and proxies cap URL length, so medium pastes failed.
The SSE stream then shows real-time progress as each graph node finishes.
"""

import json
import time
import uuid
import logging
import threading
from typing import Optional, List

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from app.code_review_agent.runner import run_review, stream_review
from app.services.git_fetcher import GitFetcher, validate_repo_url
from app.core import llm_routing
from app.core.auth import AuthContext, audit, require_role
from app.core.database import claim_or_404, save_exchange

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/py/code-review", tags=["Code Review Agent"])


# ---------------------------------------------------------------------------
# Request / Response models
# ---------------------------------------------------------------------------

class CodeReviewRequest(BaseModel):
    code: str


class ReviewJobRequest(BaseModel):
    code: str
    session_id: Optional[str] = None
    module: str = "code-reviewer"


class RepoJobRequest(BaseModel):
    url: str
    token: Optional[str] = None   # in the body, never the URL, so it stays out of logs and history
    session_id: Optional[str] = None
    module: str = "code-reviewer"


# Jobs waiting for their stream to open. In memory, so this needs a single
# worker process (same as the CLI session store).
MAX_SNIPPET_BYTES = 150_000   # same budget as a repo review prompt
JOB_TTL_S = 300
_pending_jobs: dict[str, tuple[float, BaseModel, AuthContext]] = {}
_jobs_lock = threading.Lock()


def _store_job(req: BaseModel, ctx: AuthContext) -> str:
    job_id = str(uuid.uuid4())
    now = time.time()
    with _jobs_lock:
        # Drop jobs whose stream was never opened
        for stale in [j for j, (t, _, _) in _pending_jobs.items() if now - t > JOB_TTL_S]:
            del _pending_jobs[stale]
        _pending_jobs[job_id] = (now, req, ctx)
    return job_id


def _take_job(job_id: str, kind: type, ctx: AuthContext):
    """Remove and return (request, ctx it was created with) for a job of the given type started
    by this user, or None if missing, expired, the wrong kind, or someone else's.

    The stream is often opened with EventSource, which can't send X-Workspace-Id, so the
    stream's own ctx may name the personal workspace; results are saved with the job's ctx."""
    with _jobs_lock:
        entry = _pending_jobs.get(job_id)
        if entry is None or not isinstance(entry[1], kind) or entry[2].user_id != ctx.user_id:
            return None
        del _pending_jobs[job_id]
    created, req, job_ctx = entry
    return (req, job_ctx) if time.time() - created <= JOB_TTL_S else None


def _job_not_found() -> StreamingResponse:
    # Send the reason as an SSE event; a plain 404 reaches EventSource as an unexplained error
    def event():
        yield f"data: {json.dumps({'status': 'error', 'message': 'Review job not found or expired. Please start the review again.', 'data': {}})}\n\n"
    return StreamingResponse(event(), media_type="text/event-stream")


class BugItem(BaseModel):
    description: str
    severity: str
    line_ref: str
    category: str


class SecurityItem(BaseModel):
    description: str
    severity: str
    category: str
    line_ref: str


class CodeReviewResponse(BaseModel):
    bugs: List[BugItem]
    security: List[SecurityItem]
    complexity: str
    explanation: str
    health_score: int
    refactoring: List[str]
    unit_tests: str
    language: str
    line_count: int
    structure: dict
    error: Optional[str] = None


# ---------------------------------------------------------------------------
# Endpoint 1: Blocking run
# ---------------------------------------------------------------------------

@router.post("/run", response_model=CodeReviewResponse)
def run_code_review(request: CodeReviewRequest,
                    ctx: AuthContext = Depends(require_role("editor"))) -> CodeReviewResponse:
    """
    Run the full Code Review Agent and return the complete result.

    This is a blocking endpoint: it waits for the whole review (one combined
    model call plus validation, dedup and scoring) before returning. Typical
    response time: 10-60 seconds depending on code size and LLM provider.

    A failed review returns 502 with the reason, never a clean score.
    Use POST /jobs and its stream for real-time progress updates.
    """
    logger.info("Code review requested (%d chars)", len(request.code))
    audit(ctx, "code_review.run", details={"chars": len(request.code), "source": "run"})

    with llm_routing.scope(ctx.workspace_id, "code-reviewer"):
        final_state = run_review(request.code, repo_name="web-ui-snippet")
    if final_state.get("error") or final_state.get("status") != "complete":
        # Don't report a failed run as a clean review with a score of 100
        raise HTTPException(status_code=502, detail=final_state.get("error") or "The review did not finish.")

    # Map unified findings back to legacy response shape
    all_findings = final_state.get("deduplicated_findings", final_state.get("raw_findings", []))
    bugs = [f for f in all_findings if f.get("agent") in ("bug",)]
    security = [f for f in all_findings if f.get("agent") in ("security",)]

    return CodeReviewResponse(
        bugs=[BugItem(**{k: b.get(k, "") for k in ("description", "severity", "line_ref", "category")}) for b in bugs],
        security=[SecurityItem(**{k: s.get(k, "") for k in ("description", "severity", "category", "line_ref")}) for s in security],
        complexity="",
        explanation=final_state.get("explanation", ""),
        health_score=final_state.get("health_score", 100),
        refactoring=final_state.get("refactoring", []),
        unit_tests=final_state.get("generated_tests", ""),
        language="unknown",
        line_count=0,
        structure={},
        error=final_state.get("error"),
    )


# ---------------------------------------------------------------------------
# Endpoint 2: SSE streaming
# ---------------------------------------------------------------------------

@router.post("/jobs")
def create_review_job(req: ReviewJobRequest, ctx: AuthContext = Depends(require_role("editor"))) -> dict:
    """Store the snippet and return a job id; the browser then opens the stream for it."""
    if not req.code.strip():
        raise HTTPException(status_code=400, detail="Please enter code to review.")
    size = len(req.code.encode("utf-8"))
    if size > MAX_SNIPPET_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"Code is {size // 1000} KB; the limit is {MAX_SNIPPET_BYTES // 1000} KB. Review a smaller part.",
        )

    llm_routing.resolve(ctx.workspace_id, "code-reviewer")   # 409 now if the workspace has no model
    if req.session_id:
        claim_or_404(ctx, req.session_id, "Snippet Review", req.module)
    job_id = _store_job(req, ctx)
    audit(ctx, "code_review.run", "conversation", req.session_id, {"bytes": size, "source": "snippet"})
    logger.info("Created code review job %s (%d bytes)", job_id, size)
    return {"job_id": job_id}


@router.get("/jobs/{job_id}/stream")
def stream_code_review(job_id: str, request: Request,
                       ctx: AuthContext = Depends(require_role("editor"))) -> StreamingResponse:
    """
    Run the Code Review Agent for a job created by POST /jobs and stream
    progress updates via SSE. Each job can be streamed once.

    Node sequence:
        context_builder → combined_review → validate_findings
        → deduplicate_findings → aggregate_report → finalize_review → complete

    The final "complete" event includes the full review result so the
    frontend does NOT need a second /run call.
    """
    job = _take_job(job_id, ReviewJobRequest, ctx)
    if job is None:
        return _job_not_found()
    req, ctx = job

    code, session_id, module = req.code, req.session_id, req.module
    logger.info("SSE stream opened for code review job %s (%d chars)", job_id, len(code))

    async def event_generator():
        import json
        import threading
        from queue import Queue, Empty
        import asyncio
        import time

        q = Queue()
        # Set when the stream ends for any reason (including a closed tab) so the
        # worker stops calling the LLM for a review nobody will see.
        cancel = threading.Event()

        def worker():
            try:
                final_result_data = {}
                # The workspace's model and key, for the LLM calls on this thread
                with llm_routing.scope(ctx.workspace_id, "code-reviewer"):
                    for update in stream_review(code, repo_name="web-ui-snippet", cancel=cancel):
                        if update.get("status") == "complete" and "data" in update:
                            final_result_data = update["data"]
                        json_str = json.dumps(update)
                        q.put(f"data: {json_str}\n\n")

                if session_id and final_result_data:
                    try:
                        save_exchange(ctx, session_id, "Snippet Review", module, code, json.dumps(final_result_data))
                    except Exception as exc:
                        logger.error("Failed to persist code review to DB: %s", exc)

                q.put(None)
            except Exception as exc:
                error_event = json.dumps({
                    "status": "error",
                    "message": str(exc),
                    "data": {},
                })
                q.put(f"data: {error_event}\n\n")
                q.put(None)

        threading.Thread(target=worker, daemon=True).start()

        last_ping = time.time()
        try:
            while True:
                try:
                    item = q.get_nowait()
                    if item is None:
                        break
                    yield item
                    last_ping = time.time()
                except Empty:
                    await asyncio.sleep(0.5)
                    if await request.is_disconnected():
                        break
                    if time.time() - last_ping > 15:
                        ping_event = json.dumps({"status": "ping", "message": "Analyzing code... Please hold on."})
                        yield f"data: {ping_event}\n\n"
                        last_ping = time.time()
        finally:
            # Runs on normal completion, on a detected disconnect, and when the
            # server cancels this generator because the client went away.
            cancel.set()

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


# ---------------------------------------------------------------------------
# Endpoint 3: SSE streaming for Repositories (GitHub / GitLab)
# ---------------------------------------------------------------------------

@router.post("/repo-jobs")
def create_repo_review_job(req: RepoJobRequest, ctx: AuthContext = Depends(require_role("editor"))) -> dict:
    """Store the repo URL and access token; the browser then opens the stream for the job id."""
    if not req.url.strip():
        raise HTTPException(status_code=400, detail="Please choose a repository to review.")
    try:
        req.url = validate_repo_url(req.url)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    llm_routing.resolve(ctx.workspace_id, "code-reviewer")   # 409 now if the workspace has no model
    if req.session_id:
        claim_or_404(ctx, req.session_id, f"Repo: {req.url.rstrip('/').split('/')[-1]}", req.module)
    job_id = _store_job(req, ctx)
    audit(ctx, "code_review.run", "conversation", req.session_id, {"repo": req.url, "source": "repo"})
    logger.info("Created repo review job %s for %s", job_id, req.url)
    return {"job_id": job_id}


@router.get("/repo-jobs/{job_id}/stream")
def stream_repo_review(job_id: str, request: Request,
                       ctx: AuthContext = Depends(require_role("editor"))) -> StreamingResponse:
    """
    Clones the repository for a job created by POST /repo-jobs, extracts source
    files, and streams the review progress. Each job can be streamed once.
    """
    job = _take_job(job_id, RepoJobRequest, ctx)
    if job is None:
        return _job_not_found()
    req, ctx = job

    url, token, session_id, module = req.url, req.token, req.session_id, req.module
    logger.info("SSE stream opened for repo review job %s: %s", job_id, url)

    async def event_generator():
        import json
        import threading
        from queue import Queue, Empty
        import asyncio
        import time

        q = Queue()
        # Set when the stream ends for any reason (including a closed tab) so the
        # worker stops calling the LLM for a review nobody will see.
        cancel = threading.Event()

        def worker():
            try:
                q.put(f"data: {json.dumps({'status': 'cloning', 'message': f'Cloning repository {url}...', 'data': {}})}\n\n")
                from app.services.git_fetcher import GitFetcher, CloneCancelled
                try:
                    extracted_files, skipped = GitFetcher.clone_and_extract(url, token, cancel=cancel)
                except CloneCancelled:
                    logger.info("Repo review for %s cancelled during clone: client disconnected", url)
                    q.put(None)
                    return
                if cancel.is_set():
                    logger.info("Repo review for %s cancelled after clone: client disconnected", url)
                    q.put(None)
                    return
                
                if not extracted_files:
                    q.put(f"data: {json.dumps({'status': 'error', 'message': 'No supported source code files found in repository.', 'data': {}})}\n\n")
                    q.put(None)
                    return
                    
                skip_labels = {
                    "generated": "generated",
                    "too_large": "over 50 KB",
                    "over_total_limit": "over the total size limit",
                    "over_file_count": "over the 20-file limit",
                    "symlink": "symlinks or special files",
                }
                skip_note = ", ".join(f"{n} {skip_labels[k]}" for k, n in skipped.items() if n)
                prep_message = f"Extracted {len(extracted_files)} files" + (f" (skipped {skip_note})" if skip_note else "") + ". Preparing for analysis..."
                q.put(f"data: {json.dumps({'status': 'preparing', 'message': prep_message, 'data': {'file_count': len(extracted_files), 'skipped': skipped}})}\n\n")
                
                code_context = f"# Repository Scan: {url}\n\n"
                for file in extracted_files:
                    code_context += f"--- FILE: {file['filepath']} ---\n{file['content']}\n\n"
                    
                final_result_data = {}
                with llm_routing.scope(ctx.workspace_id, "code-reviewer"):
                    for update in stream_review(code_context, repo_name=url, cancel=cancel):
                        if update.get("status") == "complete" and "data" in update:
                            final_result_data = update["data"]
                        q.put(f"data: {json.dumps(update)}\n\n")
                    
                if session_id and final_result_data:
                    try:
                        save_exchange(ctx, session_id, f"Repo: {url.rstrip('/').split('/')[-1]}", module,
                                      url, json.dumps(final_result_data))
                    except Exception as exc:
                        logger.error("Failed to persist repo code review to DB: %s", exc)
                        
                q.put(None)
            except Exception as e:
                q.put(f"data: {json.dumps({'status': 'error', 'message': str(e), 'data': {}})}\n\n")
                q.put(None)

        threading.Thread(target=worker, daemon=True).start()

        last_ping = time.time()
        try:
            while True:
                try:
                    item = q.get_nowait()
                    if item is None:
                        break
                    yield item
                    last_ping = time.time()
                except Empty:
                    await asyncio.sleep(0.5)
                    if await request.is_disconnected():
                        break
                    if time.time() - last_ping > 15:
                        # Send a JSON ping event to keep connection alive and inform the user
                        ping_event = json.dumps({"status": "ping", "message": "Still analyzing massive codebase... Please hold on."})
                        yield f"data: {ping_event}\n\n"
                        last_ping = time.time()
        finally:
            # Runs on normal completion, on a detected disconnect, and when the
            # server cancels this generator because the client went away.
            cancel.set()

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
