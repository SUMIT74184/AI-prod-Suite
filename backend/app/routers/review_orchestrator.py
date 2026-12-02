"""
routers/review_orchestrator.py
==============================
API for the `lumina` command-line reviewer.

    POST /api/v1/review/cli            start a review of a git diff or of files
    POST /api/v1/review/tool_result    send back files the review asked to read
    GET  /api/v1/review/history        recent code reviews in the workspace
    GET  /api/v1/review/history/{id}   one saved review
    GET  /api/v1/review/status         who you are and which model reviews will use

A review may pause and ask the CLI to read files from the user's machine
("pending_tool_calls"); the CLI runs them locally and resumes the review with
/tool_result. Finished reviews are saved to the workspace's Code Reviewer
history (unless save=false), so they also appear in the web app.

Callers sign in with a browser session or a personal access token (lum_…).
A paused review can only be resumed by the user who started it.
"""

import json
import logging
import threading
import time
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator

from app.code_review_agent.runner import SESSION_TTL_S, handle_tool_response, start_cli_review
from app.core import llm_routing
from app.core.auth import AuthContext, audit, require_role
from app.core.database import get_session, get_user_sessions, save_exchange
from app.core.llm_errors import LLMNotConfigured

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/review", tags=["Review Orchestrator"])

MODULE = "code-reviewer"
MAX_INPUT_BYTES = 150_000       # same budget as the web editor and repository reviews
MAX_RULES = 20
MAX_RULE_CHARS = 300

# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------


class CLIReviewRequest(BaseModel):
    repo_name: str = Field(default="local", max_length=200)
    git_diff: str                                   # a unified diff, or files as "--- FILE: path ---" blocks
    source: Literal["diff", "files"] = "diff"
    rules: List[str] = []
    save: bool = True
    title: Optional[str] = Field(default=None, max_length=120)

    @field_validator("rules")
    @classmethod
    def _rules(cls, v: List[str]) -> List[str]:
        cleaned = [" ".join(str(r).split())[:MAX_RULE_CHARS] for r in v if str(r).strip()]
        return cleaned[:MAX_RULES]


class ToolResult(BaseModel):
    tool_call_id: str
    result: Any


class ToolResponseRequest(BaseModel):
    session_id: str
    results: List[ToolResult]


# Reviews started by the CLI, kept until they finish so the result can be saved
# with the request's details (same single-process assumption as the session store).
_pending: Dict[str, Dict[str, Any]] = {}
_pending_lock = threading.Lock()


def _remember(session_id: str, req: CLIReviewRequest) -> None:
    now = time.time()
    with _pending_lock:
        for sid in [s for s, m in _pending.items() if now - m["at"] > SESSION_TTL_S]:
            del _pending[sid]
        _pending[session_id] = {"at": now, "req": req}


def _forget(session_id: str) -> Optional[CLIReviewRequest]:
    with _pending_lock:
        meta = _pending.pop(session_id, None)
    return meta["req"] if meta else None


def _result(state: dict) -> Dict[str, Any]:
    """The finished review, in the same shape the web app saves and shows."""
    return {
        "findings": state.get("deduplicated_findings", []),
        "fixes": state.get("generated_fixes", []),
        "health_score": state.get("health_score", 100),
        "explanation": state.get("explanation", ""),
        "refactoring": state.get("refactoring", []),
        "generated_tests": state.get("generated_tests", ""),
        "error": None,
    }


def _respond(ctx: AuthContext, session_id: str, state: dict) -> dict:
    """Tool calls to run, or the finished review (saved to the workspace)."""
    if state.get("error"):
        _forget(session_id)
        # Don't report a failed run as a clean review
        raise HTTPException(status_code=502, detail=state["error"])
    if state.get("pending_tool_calls"):
        return {"status": "pending_tools", "session_id": session_id, "tool_calls": state["pending_tool_calls"]}

    result = _result(state)
    req = _forget(session_id)
    conversation_id = None
    if req is not None and req.save:
        title = req.title or f"CLI · {req.repo_name}" + (" (diff)" if req.source == "diff" else "")
        try:
            save_exchange(ctx, session_id, title[:120], MODULE, req.git_diff, json.dumps(result))
            conversation_id = session_id
        except Exception as exc:
            logger.error("Failed to save CLI review %s: %s", session_id, exc)
    return {"status": "complete", "session_id": session_id, "conversation_id": conversation_id, **result}


# ---------------------------------------------------------------------------
# Reviews
# ---------------------------------------------------------------------------

@router.post("/cli")
def start_cli_review_endpoint(req: CLIReviewRequest, ctx: AuthContext = Depends(require_role("editor"))):
    """
    Start a review. If the agent needs files, the response has status
    "pending_tools" and the tool calls to run; send the results to /tool_result.
    """
    if not req.git_diff.strip():
        raise HTTPException(status_code=400, detail="Nothing to review: the diff or file list is empty.")
    size = len(req.git_diff.encode("utf-8"))
    if size > MAX_INPUT_BYTES:
        raise HTTPException(status_code=413, detail=f"The review input is {size // 1000} KB; the limit is "
                                                    f"{MAX_INPUT_BYTES // 1000} KB. Review fewer files.")
    llm_routing.resolve(ctx.workspace_id, MODULE)        # 409 now if the workspace has no model
    audit(ctx, "code_review.run", details={"repo": req.repo_name, "source": f"cli-{req.source}", "bytes": size,
                                           "rules": len(req.rules), "token": bool(ctx.token_id)})
    logger.info("Starting CLI review for %s (%s, %d bytes)", req.repo_name, req.source, size)
    with llm_routing.scope(ctx.workspace_id, MODULE):
        session_id, state = start_cli_review(req.git_diff, req.repo_name, owner=ctx.user_id, rules=req.rules)
    _remember(session_id, req)
    return _respond(ctx, session_id, state)


@router.post("/tool_result")
def submit_tool_result(req: ToolResponseRequest, ctx: AuthContext = Depends(require_role("editor"))):
    """Resume a paused review with the files the CLI read on the user's machine."""
    logger.info("Received tool results for session: %s", req.session_id)
    tool_results_dict = {tr.tool_call_id: tr.result for tr in req.results}
    try:
        with llm_routing.scope(ctx.workspace_id, MODULE):
            state = handle_tool_response(req.session_id, tool_results_dict, owner=ctx.user_id)
    except ValueError as e:
        status = 409 if "already being resumed" in str(e) or "not waiting" in str(e) else 404
        raise HTTPException(status_code=status, detail=str(e))
    return _respond(ctx, req.session_id, state)


# ---------------------------------------------------------------------------
# History and status
# ---------------------------------------------------------------------------

@router.get("/history")
def history(limit: int = 20, ctx: AuthContext = Depends(require_role("viewer"))) -> List[Dict[str, Any]]:
    """Recent Code Reviewer reviews in the workspace (from the CLI and the web app)."""
    sessions = get_user_sessions(ctx, MODULE)[: max(1, min(limit, 100))]
    return [{"id": s["id"], "title": s["title"], "created_at": s.get("created_at")} for s in sessions]


@router.get("/history/{review_id}")
def history_item(review_id: str, ctx: AuthContext = Depends(require_role("viewer"))) -> Dict[str, Any]:
    data = get_session(ctx, review_id)
    if not data or data["session"].get("module") != MODULE:
        raise HTTPException(status_code=404, detail="Review not found.")
    msgs = data["messages"]
    question = next((m["content"] for m in msgs if m["role"] == "user"), "")
    answer = next((m["content"] for m in msgs if m["role"] == "assistant"), "")
    try:
        result = json.loads(answer)
    except (json.JSONDecodeError, TypeError):
        result = {"explanation": answer}
    return {"id": review_id, "title": data["session"].get("title"), "created_at": data["session"].get("created_at"),
            "input_preview": question[:2000], "result": result if isinstance(result, dict) else {}}


@router.get("/status")
def status(ctx: AuthContext = Depends(require_role("viewer"))) -> Dict[str, Any]:
    """For `lumina doctor` and `lumina whoami`: the caller, their role, and the review model."""
    try:
        model, model_error = llm_routing.resolve(ctx.workspace_id, MODULE).describe(), None
    except LLMNotConfigured as exc:
        model, model_error = None, str(exc)
    return {"user_id": ctx.user_id, "email": ctx.email, "name": ctx.name, "workspace_id": ctx.workspace_id,
            "role": ctx.role, "can_review": ctx.has_role("editor"), "model": model, "model_error": model_error,
            "via_token": bool(ctx.token_id)}
