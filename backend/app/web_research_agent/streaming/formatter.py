"""
streaming/formatter.py
======================
Turns graph events into the SSE payloads the frontend renders.

Every event is {"status": ..., "message": ..., "data": {...}}:
    plan | search | read | analyze | write_report   — a node finished
    progress                                         — live progress inside a node
    report_delta                                     — a piece of the report being written
    complete                                         — final result (built in runner.py)
"""

from typing import Any, Dict

from app.web_research_agent.modes import get_mode
from app.web_research_agent.streaming.insights import (
    detect_report_sections, extract_new_domains, extract_top_results,
)

_NODE_MESSAGES = {
    "plan": "Research plan ready",
    "search": "Search round complete",
    "read": "Pages read",
    "analyze": "Evidence analysed",
    "write_report": "Report written",
}


def format_stream_event(node_name: str, out: dict, state: Dict[str, Any] = None) -> Dict[str, Any]:
    """`out` is the node's partial update; `state` the merged state after it (for round-aware counts)."""
    state = state or out
    data: Dict[str, Any] = {}
    message = _NODE_MESSAGES.get(node_name, f"{node_name} finished")

    if node_name == "plan":
        mode = get_mode(out.get("mode", "general"))
        data.update(mode=mode.id, mode_label=mode.label, title=out.get("title", ""),
                    sub_queries=out.get("sub_queries", []), query_count=len(out.get("sub_queries", [])),
                    seed_urls=out.get("seed_urls", []))
        message = f"{mode.label}: {len(data['sub_queries'])} search angles planned"

    elif node_name == "search":
        round_no = out.get("iteration", 1)
        results = out.get("search_results", [])
        this_round = [r for r in results if getattr(r, "round", 1) == round_no]
        data.update(iteration=round_no, result_count=len(this_round), total_results=len(results),
                    top_results=extract_top_results(this_round, limit=6),
                    new_domains=extract_new_domains([r.url for r in this_round]),
                    providers=out.get("stats", {}).get("providers", {}),
                    papers=sum(1 for r in this_round if r.kind == "paper"))
        message = f"Round {round_no}: {len(this_round)} results"

    elif node_name == "read":
        sources = out.get("sources", [])
        round_no = state.get("iteration", 1)
        new = [s for s in sources if s.round == round_no]
        data.update(new_sources=[s.card() for s in new], sources=[s.card() for s in sources],
                    pages_fetched=len(sources), total_words=sum(s.word_count for s in sources))
        message = f"Read {len(new)} new sources ({len(sources)} total)"

    elif node_name == "analyze":
        a = out.get("analysis", {}) or {}
        data.update(needs_more=out.get("needs_more", False), synthesis=a.get("synthesis", ""),
                    key_points=a.get("key_points", []), contradictions=a.get("contradictions", []),
                    gaps=a.get("gaps", []), follow_up_queries=a.get("follow_up_queries", []),
                    confidence=a.get("confidence", ""),
                    suggested_questions=out.get("suggested_questions", []))
        message = ("Gaps found — searching again" if data["needs_more"] else "Enough evidence — writing report")

    elif node_name == "write_report":
        report = out.get("report", "")
        data.update(report_length=len(report), sections=detect_report_sections(report),
                    cited=out.get("stats", {}).get("cited_sources"))

    if out.get("warnings") and out.get("warnings") != (state.get("_prev_warnings") or []):
        data["warnings"] = out["warnings"]
    return {"status": node_name, "message": message, "data": data}


def format_custom_event(event: Dict[str, Any]) -> Dict[str, Any]:
    if event.get("stage") == "report_delta":
        return {"status": "report_delta", "message": "", "data": {"text": event.get("text", "")}}
    return {"status": "progress", "message": event.get("message", ""), "data": event}
