"""
nodes/plan.py
=============
Node 1: understand the question and plan the search.

Decides the research mode (unless the user chose one), a report title and a
set of search queries — one per angle the mode needs covered. URLs pasted into
the question become seed sources that are always read first (e.g. the arXiv
link of the paper being studied).
"""

import logging
import time

from app.core.llm_client import LLMCancelled
from app.web_research_agent.config import PLAN_TIMEOUT, depth_for
from app.web_research_agent.llm import call_llm, parse_json, str_list
from app.web_research_agent.modes import MODES, find_urls, get_mode, guess_mode, strip_urls
from app.web_research_agent.state import AgentState

logger = logging.getLogger(__name__)

SYSTEM = """\
You are the planning step of a web research agent. You turn a user's question into a search plan.
Reply with ONE JSON object and nothing else."""


def _prompt(query: str, mode_id: str, n: int, time_range: str) -> str:
    modes = "\n".join(f'  "{m.id}": {m.label} — for {m.reader}' for m in MODES.values())
    if mode_id == "auto":
        mode_line = f"First choose the best mode for this question:\n{modes}\n"
        angles = "\n".join(f'  {m.id}: {m.planner_angles}' for m in MODES.values())
        angle_line = f"Then write queries covering the angles of the chosen mode:\n{angles}"
    else:
        mode = get_mode(mode_id)
        mode_line = f'The mode is fixed: "{mode.id}" ({mode.label}).\n'
        angle_line = f"Cover these angles: {mode.planner_angles}"
    recency = f"\nThe user wants results from the past {time_range}." if time_range != "any" else ""
    return f"""\
User question:
<question>
{query}
</question>
{recency}
{mode_line}
{angle_line}

Write exactly {n} web search queries.
- Each query targets a different angle and reads like something typed into a search engine (3–10 words).
- Use precise names, versions and technical terms; no quotation marks around whole queries.
- If the question is about a specific paper, query 1 must be the paper's exact title (plus "arxiv" if it is a preprint).

JSON shape:
{{"mode": "<one of: {', '.join(MODES)}>",
  "title": "<short descriptive title for the report>",
  "paper_title": "<exact title of the paper being studied, or empty>",
  "sub_queries": ["...", "..."]}}"""


def plan_node(state: AgentState, config=None) -> dict:
    started = time.monotonic()
    query = state["query"]
    options = state["options"]
    depth = depth_for(options.get("depth", "standard"))
    chosen = options.get("mode", "auto")
    seeds = find_urls(query)
    logger.info("[plan] mode=%s depth=%s seeds=%d for %r", chosen, options.get("depth"), len(seeds), query)

    data = None
    try:
        raw = call_llm(_prompt(query, chosen, depth.sub_queries, options.get("time_range", "any")),
                       system=SYSTEM, config=config, timeout=PLAN_TIMEOUT)
        data = parse_json(raw)
    except LLMCancelled:
        raise
    except Exception as exc:
        logger.error("[plan] LLM failed: %s", exc)

    data = data or {}
    mode = chosen if chosen != "auto" else data.get("mode")
    if mode not in MODES:
        mode = guess_mode(query)
    sub_queries = str_list(data.get("sub_queries"), limit=depth.sub_queries, max_len=200)
    paper_title = str(data.get("paper_title") or "").strip()[:300]
    if not sub_queries:
        sub_queries = [strip_urls(query)[:200] or query[:200]]
    if mode == "paper" and paper_title and all(paper_title.lower() not in q.lower() for q in sub_queries):
        sub_queries = [paper_title] + sub_queries[: depth.sub_queries - 1]

    stats = dict(state["stats"])
    stats["timings"] = {**stats.get("timings", {}), "plan": round(time.monotonic() - started, 2)}
    return {
        "mode": mode,
        "title": str(data.get("title") or "").strip()[:200] or strip_urls(query)[:120] or query[:120],
        "sub_queries": sub_queries,
        "pending_queries": sub_queries,
        "seed_urls": seeds,
        "stats": {**stats, "paper_title": paper_title},
        "status": "plan",
    }
