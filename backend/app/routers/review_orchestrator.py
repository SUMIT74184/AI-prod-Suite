"""
routers/review_orchestrator.py
==============================
Handles API endpoints for the Production Code Review Agent.
Supports the CLI interactive protocol. Requires a signed-in user; a CLI
session can only be resumed by the user who started it.
"""

import logging
from typing import Optional, Dict, Any, List
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.code_review_agent.runner import start_cli_review, handle_tool_response
from app.core import llm_routing
from app.core.auth import AuthContext, audit, require_role

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/review", tags=["Review Orchestrator"])

# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------

class CLIReviewRequest(BaseModel):
    repo_name: str
    git_diff: str

class ToolResult(BaseModel):
    tool_call_id: str
    result: Any

class ToolResponseRequest(BaseModel):
    session_id: str
    results: List[ToolResult]

# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

def _review_response(session_id: str, state: dict) -> dict:
    """Shape a session's state for the CLI: tool calls to run, or the finished review."""
    if state.get("error"):
        # Don't report a failed run as a clean review
        raise HTTPException(status_code=502, detail=state["error"])
    if state.get("pending_tool_calls"):
        return {
            "status": "pending_tools",
            "session_id": session_id,
            "tool_calls": state["pending_tool_calls"],
        }
    return {
        "status": "complete",
        "session_id": session_id,
        "findings": state.get("deduplicated_findings", []),
        "fixes": state.get("generated_fixes", []),
        "health_score": state.get("health_score", 100),
        # Same result as the web UI gets from the same graph
        "explanation": state.get("explanation", ""),
        "refactoring": state.get("refactoring", []),
        "generated_tests": state.get("generated_tests", ""),
    }


@router.post("/cli")
def start_cli_review_endpoint(req: CLIReviewRequest, ctx: AuthContext = Depends(require_role("editor"))):
    """
    Start a review job from the CLI. Each call gets its own session id.
    If the agent needs files, the response has status "pending_tools" and the
    tool calls to run; send the results to /tool_result with the session id.
    """
    logger.info("Starting CLI review for repo: %s", req.repo_name)
    audit(ctx, "code_review.run", details={"repo": req.repo_name, "source": "cli"})
    with llm_routing.scope(ctx.workspace_id, "code-reviewer"):
        session_id, state = start_cli_review(req.git_diff, req.repo_name, owner=ctx.user_id)
    return _review_response(session_id, state)


@router.post("/tool_result")
def submit_tool_result(req: ToolResponseRequest, ctx: AuthContext = Depends(require_role("editor"))):
    """
    Submit the results of tools executed securely on the CLI's local machine.
    The paused review carries on from where it stopped.
    """
    logger.info("Received tool results for session: %s", req.session_id)
    tool_results_dict = {tr.tool_call_id: tr.result for tr in req.results}
    try:
        with llm_routing.scope(ctx.workspace_id, "code-reviewer"):
            state = handle_tool_response(req.session_id, tool_results_dict, owner=ctx.user_id)
    except ValueError as e:
        status = 409 if "already being resumed" in str(e) or "not waiting" in str(e) else 404
        raise HTTPException(status_code=status, detail=str(e))
    return _review_response(req.session_id, state)
