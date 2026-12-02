"""
code_review_agent/runner.py
=============================
Public API for the Code Review Agent.
"""

import time
import uuid
import logging
import threading
from typing import Generator, Dict, Any, Optional, Tuple

from langgraph.types import Command

from app.code_review_agent.graph import compiled_graph, cli_graph, cli_checkpointer
from app.code_review_agent.state import ReviewState, initial_state
from app.core.llm_client import LLMCancelled

logger = logging.getLogger(__name__)

# CLI sessions waiting for files. The graph state itself lives in the LangGraph
# checkpointer under thread_id = session id; this only tracks age and in-flight resumes.
SESSION_TTL_S = 30 * 60
_sessions: Dict[str, Tuple[float, str]] = {}   # session id -> (created at, owner user id)
_resuming: set = set()
_sessions_lock = threading.Lock()


def _config(session_id: str) -> dict:
    return {"configurable": {"thread_id": session_id}}


def _end_session(session_id: str) -> None:
    with _sessions_lock:
        _sessions.pop(session_id, None)
    cli_checkpointer.delete_thread(session_id)


def _purge_stale_sessions() -> None:
    """Drop sessions whose CLI never sent the files back."""
    now = time.time()
    with _sessions_lock:
        stale = [sid for sid, (created, _) in _sessions.items() if now - created > SESSION_TTL_S]
    for sid in stale:
        logger.info("Dropping abandoned CLI review session %s", sid)
        _end_session(sid)


def _session_result(session_id: str) -> ReviewState:
    """Current state of a session; frees it if the review has finished."""
    snapshot = cli_graph.get_state(_config(session_id))
    state = dict(snapshot.values)
    if not snapshot.next:
        _end_session(session_id)
    return state


def run_review(git_diff: str, repo_name: str = "unknown") -> ReviewState:
    """
    Run a full review in one go (no tool calls). Used by POST /api/py/code-review/run.
    """
    logger.info("Starting production code review agent for %s", repo_name)
    state = initial_state(git_diff, repo_name)
    try:
        return compiled_graph.invoke(state)
    except Exception as exc:
        logger.error("Code review agent failed: %s", exc)
        state["error"] = str(exc)
        return state


def start_cli_review(git_diff: str, repo_name: str = "unknown", owner: str = "",
                     rules: Optional[list] = None) -> Tuple[str, ReviewState]:
    """
    Start a CLI review in its own session. Returns (session_id, state).

    If the agent wants files, the graph pauses in await_tools and the state has
    pending_tool_calls; send the results to handle_tool_response with the session id.
    """
    _purge_stale_sessions()
    session_id = str(uuid.uuid4())
    with _sessions_lock:
        _sessions[session_id] = (time.time(), owner)
    logger.info("Starting CLI review session %s for %s", session_id, repo_name)

    try:
        cli_graph.invoke(initial_state(git_diff, repo_name, allow_tool_calls=True, rules=rules),
                         _config(session_id))
        return session_id, _session_result(session_id)
    except Exception as exc:
        logger.error("CLI review %s failed: %s", session_id, exc)
        _end_session(session_id)
        state = initial_state(git_diff, repo_name)
        state["error"] = str(exc)
        return session_id, state


def handle_tool_response(session_id: str, tool_results: Dict[str, Any], owner: str = "") -> ReviewState:
    """
    Resume a paused CLI session with the tool results (keyed by tool call id).
    The graph carries on from await_tools; it does not start over.

    Raises:
        ValueError if the session is unknown, someone else's, expired, not waiting, or already resuming.
    """
    logger.info("Resuming CLI review session %s", session_id)
    with _sessions_lock:
        # Another user's session looks the same as a missing one
        if session_id not in _sessions or _sessions[session_id][1] != owner:
            raise ValueError("Session not found or expired.")
        if session_id in _resuming:
            raise ValueError("Session is already being resumed.")
        _resuming.add(session_id)

    try:
        if not cli_graph.get_state(_config(session_id)).next:
            raise ValueError("Session is not waiting for tool results.")
        cli_graph.invoke(Command(resume=tool_results), _config(session_id))
        return _session_result(session_id)
    except ValueError:
        raise
    except Exception as exc:
        logger.error("CLI review %s failed on resume: %s", session_id, exc)
        _end_session(session_id)
        return {"error": str(exc)}
    finally:
        with _sessions_lock:
            _resuming.discard(session_id)


def stream_review(git_diff: str, repo_name: str = "unknown",
                  cancel: Optional[threading.Event] = None) -> Generator[Dict[str, Any], None, None]:
    """
    Run the production code review agent and yield a progress update after each node.
    Used for Web UI streaming (Server-Sent Events).

    If `cancel` is set (the browser went away), the in-flight LLM call is
    abandoned and no further nodes run.
    """
    logger.info("Streaming production code review agent for %s", repo_name)
    state = initial_state(git_diff, repo_name)
    final_state: Dict[str, Any] = dict(state)
    config = {"configurable": {"cancel": cancel}} if cancel is not None else None

    try:
        for event in compiled_graph.stream(state, config=config):
            if cancel is not None and cancel.is_set():
                logger.info("Review for %s cancelled: client disconnected", repo_name)
                return
            for node_name, node_output in event.items():
                if node_name.startswith("__"):
                    continue

                # Merge node output into tracked state
                final_state.update(node_output)

                yield {
                    "status": node_name,
                    "message": f"Running {node_name}...",
                    "data": {
                        "raw_findings": final_state.get("raw_findings", []),
                        "validated_findings": final_state.get("validated_findings", []),
                        "deduplicated_findings": final_state.get("deduplicated_findings", []),
                        "health_score": final_state.get("health_score", 100),
                        "explanation": final_state.get("explanation", ""),
                        "refactoring": final_state.get("refactoring", []),
                        "generated_tests": final_state.get("generated_tests", ""),
                        "generated_fixes": final_state.get("generated_fixes", [])
                    }
                }

        # Never report a run that stopped early (e.g. halted for tool calls) as a clean review.
        if final_state.get("status") != "complete":
            reason = ("it stopped to request files that this client cannot provide"
                      if final_state.get("pending_tool_calls") else f"it stopped at '{final_state.get('status')}'")
            yield {
                "status": "error",
                "message": f"Code review did not finish: {reason}.",
                "data": {}
            }
            return

        # Final complete event
        yield {
            "status": "complete",
            "message": "Code review complete!",
            "data": {
                "findings": final_state.get("deduplicated_findings", final_state.get("raw_findings", [])),
                "fixes": final_state.get("generated_fixes", []),
                "health_score": final_state.get("health_score", 100),
                "explanation": final_state.get("explanation", ""),
                "refactoring": final_state.get("refactoring", []),
                "generated_tests": final_state.get("generated_tests", ""),
                "error": final_state.get("error")
            }
        }
    except LLMCancelled:
        logger.info("Review for %s cancelled during an LLM call: client disconnected", repo_name)
        return
    except Exception as exc:
        logger.error("Stream review agent failed: %s", exc)
        yield {
            "status": "error",
            "message": f"Code review failed: {exc}",
            "data": {}
        }

