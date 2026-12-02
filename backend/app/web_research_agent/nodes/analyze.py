"""
nodes/analyze.py
================
Node 4: weigh the evidence so far and decide whether to search again.

Produces structured findings — key points with the sources behind them,
contradictions between sources, gaps — plus the exact queries that would fill
those gaps (used directly by the next search round) and questions a reader is
likely to ask next.
"""

import logging
import time
from typing import Any, Dict, List

from app.core.llm_client import LLMCancelled
from app.web_research_agent.config import ANALYZE_TIMEOUT, MAX_CONTEXT_CHARS, depth_for
from app.web_research_agent.evidence import build_context, snippets_context
from app.web_research_agent.llm import UNTRUSTED_NOTE, call_llm, emit, parse_json, short_error, str_list
from app.web_research_agent.modes import get_mode
from app.web_research_agent.state import AgentState
from app.web_research_agent.tools import terms

logger = logging.getLogger(__name__)

SYSTEM = f"""\
You are the analysis step of a web research agent. You read numbered sources and report what they
establish, where they conflict and what is still missing. Base every point only on the sources and cite
them by id (S1, S2, …). {UNTRUSTED_NOTE}
Reply with ONE JSON object and nothing else."""


def _prompt(state: AgentState, context: str, snippets: str, can_loop: bool) -> str:
    mode = get_mode(state["mode"])
    previous = "; ".join(state["sub_queries"] + [q for q in state["pending_queries"] if q not in state["sub_queries"]])
    loop_rule = (
        'Set "sufficient" to false only if important parts of the question are unanswered AND new searches '
        "are likely to fill them; then give 2–3 focused follow_up_queries that differ from the queries already run."
        if can_loop else
        'No more searching is possible: set "sufficient" to true and leave follow_up_queries empty.'
    )
    return f"""\
Research question: {state["query"]}
Report type: {mode.label} — for {mode.reader}.
Queries already run: {previous}

Sources read so far:
{context}

Search snippets from pages NOT read (weak hints only, do not treat as evidence):
{snippets or "(none)"}

{loop_rule}

JSON shape:
{{"synthesis": "<4–6 sentence summary of what the sources establish, with [S#] citations>",
  "key_points": [{{"point": "<specific finding, with numbers where available>", "sources": ["S1"]}}],
  "contradictions": [{{"topic": "...", "positions": "<who says what>", "sources": ["S2", "S4"]}}],
  "gaps": ["<important thing the sources don't answer>"],
  "follow_up_queries": ["<search query>"],
  "suggested_questions": ["<a follow-up question a reader would likely ask next>"],
  "confidence": "high | medium | low",
  "sufficient": true}}
Give 5–10 key_points, 0–4 contradictions, 0–5 gaps and 3–4 suggested_questions."""


def _clean_points(items: Any, valid: set, key: str) -> List[Dict[str, Any]]:
    out = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict) or not str(item.get(key, "")).strip():
            continue
        clean = {k: str(v).strip()[:600] for k, v in item.items() if k != "sources" and isinstance(v, str)}
        clean["sources"] = [s for s in str_list(item.get("sources"), limit=8, max_len=6) if s in valid]
        out.append(clean)
    return out[:12]


def _legacy_text(raw: str) -> Dict[str, Any]:
    """Accept the old SYNTHESIS/GAPS/DECISION text format if the model ignores the JSON instruction."""
    synthesis = raw.split("SYNTHESIS:", 1)[-1].split("GAPS:")[0].strip() if "SYNTHESIS:" in raw else raw[:800]
    gaps = raw.split("GAPS:", 1)[1].split("DECISION:")[0].strip() if "GAPS:" in raw else ""
    return {"synthesis": synthesis, "gaps": str_list(gaps), "sufficient": "NEED_MORE" not in raw}


def analyze_node(state: AgentState, config=None) -> dict:
    started = time.monotonic()
    depth = depth_for(state["options"].get("depth", "standard"))
    round_no = state["iteration"]
    can_loop = round_no < depth.max_rounds and depth.pages_followup > 0
    sources = state["sources"]
    valid = {s.id for s in sources}
    emit({"stage": "analyze", "message": f"Weighing evidence from {len(sources)} sources…"})

    q_terms = terms(state["query"] + " " + " ".join(state["sub_queries"]))
    context = build_context(sources, q_terms, min(depth.analyze_chars, MAX_CONTEXT_CHARS))
    snippets = snippets_context(state["search_results"], {s.url for s in sources})

    data: Dict[str, Any] = {}
    error = None
    try:
        raw = call_llm(_prompt(state, context, snippets, can_loop), system=SYSTEM, config=config,
                       timeout=ANALYZE_TIMEOUT)
        data = parse_json(raw) or _legacy_text(raw)
    except LLMCancelled:
        raise
    except Exception as exc:
        logger.error("[analyze] failed: %s", exc)
        error = f"Analysis failed ({short_error(exc)})"

    already = {q.lower() for q in state["sub_queries"] + state["pending_queries"]}
    follow_ups = [q for q in str_list(data.get("follow_up_queries"), limit=3, max_len=200) if q.lower() not in already]
    sufficient = data.get("sufficient", True)
    if isinstance(sufficient, str):
        sufficient = sufficient.strip().lower() not in ("false", "no", "need_more")
    needs_more = bool(can_loop and not sufficient and follow_ups)
    # Nothing could be read at all: try another round with the gap queries if allowed
    if can_loop and not sources and follow_ups:
        needs_more = True

    confidence = str(data.get("confidence", "")).lower()
    if confidence not in ("high", "medium", "low"):
        confidence = "low" if len(sources) < 3 else "medium"

    analysis = {
        "synthesis": str(data.get("synthesis") or "").strip()[:2000],
        "key_points": _clean_points(data.get("key_points"), valid, "point"),
        "contradictions": _clean_points(data.get("contradictions"), valid, "topic"),
        "gaps": str_list(data.get("gaps"), limit=6),
        "follow_up_queries": follow_ups,
        "confidence": confidence,
    }
    stats = dict(state["stats"])
    stats["timings"] = {**stats.get("timings", {}), f"analyze_{round_no}": round(time.monotonic() - started, 2)}
    logger.info("[analyze] round %d: %s (%d key points)", round_no,
                "NEED_MORE" if needs_more else "SUFFICIENT", len(analysis["key_points"]))
    update = {
        "analysis": analysis,
        "needs_more": needs_more,
        "pending_queries": follow_ups if needs_more else [],
        "suggested_questions": str_list(data.get("suggested_questions"), limit=4, max_len=200)
                               or state["suggested_questions"],
        "stats": stats,
        "status": "analyze",
    }
    if error:
        update["warnings"] = list(state["warnings"]) + [error + " — the report is written from the sources directly."]
    return update
