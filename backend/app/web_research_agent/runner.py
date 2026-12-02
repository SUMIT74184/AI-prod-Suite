"""
web_research_agent/runner.py
=============================
Public API of the Web Research Agent.

    run_agent(query, options)               → final result dict (blocking)
    stream_agent(query, options, cancel)    → generator of SSE-ready events

Both return / end with the same result payload (see final_payload). It includes
"evidence" — the sources' most relevant text — which callers persist so
follow-up questions can be answered without searching again; strip it before
sending the payload to a browser.
"""

import logging
import threading
import time
import uuid
from typing import Any, Dict, Generator, Optional

from app.core.llm_client import LLMCancelled
from app.web_research_agent.evidence import evidence_payload
from app.web_research_agent.graph import compiled_graph
from app.web_research_agent.modes import get_mode
from app.web_research_agent.state import AgentState, ResearchOptions, initial_state
from app.web_research_agent.streaming import format_custom_event, format_stream_event
from app.web_research_agent.tools import configured_providers, terms

logger = logging.getLogger(__name__)

RECURSION_LIMIT = 40


def final_payload(state: Dict[str, Any], run_id: str, elapsed: float) -> Dict[str, Any]:
    sources = state.get("sources", [])
    mode = get_mode(state.get("mode", "general"))
    stats = dict(state.get("stats", {}))
    stats.update(elapsed=round(elapsed, 1), sources_read=len(sources),
                 words_read=sum(s.word_count for s in sources),
                 results_found=len(state.get("search_results", [])))
    analysis = state.get("analysis") or {}
    q_terms = terms(state.get("query", "") + " " + " ".join(state.get("sub_queries", [])))
    return {
        "run_id": run_id,
        "query": state.get("query", ""),
        "title": state.get("title", ""),
        "mode": mode.id,
        "mode_label": mode.label,
        "options": state.get("options", {}),
        "report": state.get("report", ""),
        "sources": [s.card() for s in sources],
        "further_reading": state.get("further_reading", []),
        "sub_queries": state.get("sub_queries", []),
        "iteration": state.get("iteration", 0),
        "analysis": {k: analysis.get(k) for k in ("synthesis", "key_points", "contradictions", "gaps", "confidence")},
        "suggested_questions": state.get("suggested_questions", []),
        "warnings": state.get("warnings", []),
        "stats": stats,
        "error": state.get("error"),
        "evidence": evidence_payload(sources, q_terms),
    }


def _config(cancel: Optional[threading.Event]) -> Dict[str, Any]:
    return {"configurable": {"cancel": cancel or threading.Event()}, "recursion_limit": RECURSION_LIMIT}


def run_agent(query: str, options: Optional[ResearchOptions] = None,
              cancel: Optional[threading.Event] = None) -> Dict[str, Any]:
    """Run the whole graph and return the final payload."""
    started = time.monotonic()
    run_id = uuid.uuid4().hex
    state = initial_state(query, options)
    try:
        final_state = compiled_graph.invoke(state, config=_config(cancel))
    except Exception as exc:
        logger.error("Research agent failed: %s", exc)
        final_state = {**state, "report": f"# Research failed\n\nThe agent hit an error: {exc}",
                       "status": "error", "error": str(exc)}
    return final_payload(final_state, run_id, time.monotonic() - started)


def stream_agent(query: str, options: Optional[ResearchOptions] = None,
                 cancel: Optional[threading.Event] = None) -> Generator[Dict[str, Any], None, None]:
    """
    Run the graph and yield an event after each node, live progress events while
    nodes work, report text as it is written, and finally a "complete" event
    carrying the full result payload.
    """
    started = time.monotonic()
    run_id = uuid.uuid4().hex
    state: AgentState = initial_state(query, options)
    merged: Dict[str, Any] = dict(state)
    logger.info("Streaming research %s: %r (%s)", run_id, query, state["options"])

    yield {"status": "start", "message": "Research started",
           "data": {"run_id": run_id, "options": state["options"], "providers": configured_providers()}}
    try:
        for mode, chunk in compiled_graph.stream(state, config=_config(cancel), stream_mode=["updates", "custom"]):
            if cancel is not None and cancel.is_set():
                logger.info("Research %s cancelled", run_id)
                return
            if mode == "custom":
                if isinstance(chunk, dict):
                    yield format_custom_event(chunk)
                continue
            for node_name, out in chunk.items():
                if node_name.startswith("__") or not isinstance(out, dict):
                    continue
                prev_warnings = merged.get("warnings", [])
                merged.update(out)
                event = format_stream_event(node_name, out, {**merged, "_prev_warnings": prev_warnings})
                yield event
    except LLMCancelled:
        logger.info("Research %s cancelled during an LLM call", run_id)
        return
    except Exception as exc:
        logger.exception("Research %s failed", run_id)
        yield {"status": "error", "message": f"Research failed: {exc}", "data": {"message": str(exc)}}
        return

    yield {"status": "complete", "message": "Research complete",
           "data": final_payload(merged, run_id, time.monotonic() - started)}
