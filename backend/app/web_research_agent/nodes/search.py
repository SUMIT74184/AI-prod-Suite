"""
nodes/search.py
===============
Node 2: run this round's queries — web (or news) and, when useful, scholarly
indexes — in parallel, and collect the hits.

Round 1 runs the planner's sub-queries; later rounds run the gap-filling queries
written by the analyze node. Every hit is tagged with its round, the query that
found it and its rank, so the read node can pick pages fairly across angles.
"""

import logging
import time
from typing import List

from app.web_research_agent.config import depth_for
from app.web_research_agent.llm import check_cancel, emit
from app.web_research_agent.modes import get_mode
from app.web_research_agent.state import AgentState, SearchResult
from app.web_research_agent.tools import SearchRequest, academic_search, configured_providers, search_many
from app.web_research_agent.tools.common import canonical_url

logger = logging.getLogger(__name__)


def search_node(state: AgentState, config=None) -> dict:
    started = time.monotonic()
    round_no = state["iteration"] + 1
    options = state["options"]
    depth = depth_for(options.get("depth", "standard"))
    mode = get_mode(state["mode"])
    queries = list(state["pending_queries"] or state["sub_queries"] or [state["query"]])
    logger.info("[search] round %d: %d queries", round_no, len(queries))
    emit({"stage": "search", "message": f"Searching {len(queries)} queries in parallel…", "round": round_no})
    check_cancel(config)

    news = mode.news
    requests = [SearchRequest(query=q, max_results=depth.results_per_query, time_range=options.get("time_range", "any"),
                              news=news, include_domains=options.get("include_domains") or [],
                              exclude_domains=options.get("exclude_domains") or [])
                for q in queries]
    outcomes = search_many(requests)

    # Scholarly indexes: for the paper itself and the first angle (round 1), or the top gap query
    papers: List[SearchResult] = []
    if (options.get("academic") or mode.academic) and not options.get("include_domains"):
        paper_title = state["stats"].get("paper_title") or ""
        if round_no == 1:
            academic_queries = ([paper_title] if paper_title else []) + queries[:1]
        else:
            academic_queries = queries[:1]
        for q in list(dict.fromkeys(academic_queries))[:2]:
            check_cancel(config)
            for r in academic_search(q, max_results=4, time_range=options.get("time_range", "any")):
                r.query, r.round = q, round_no
                papers.append(r)

    seen = {canonical_url(r.url) for r in state["search_results"]}
    all_results = list(state["search_results"])
    new_count = 0
    providers = dict(state["stats"].get("providers", {}))
    for idx, (q, outcome) in enumerate(zip(queries, outcomes)):
        if outcome.provider:
            providers[outcome.provider] = providers.get(outcome.provider, 0) + 1
        for rank, r in enumerate(outcome.results):
            key = canonical_url(r.url)
            if key in seen:
                continue
            seen.add(key)
            r.query, r.query_idx, r.round, r.rank = q, idx, round_no, rank
            all_results.append(r)
            new_count += 1
    for rank, r in enumerate(papers):
        key = canonical_url(r.url)
        if key in seen:
            continue
        seen.add(key)
        r.query_idx, r.rank = len(queries), rank   # their own "angle" in round-robin
        all_results.append(r)
        providers[r.provider] = providers.get(r.provider, 0) + 1
        new_count += 1

    warnings = list(state["warnings"])
    if new_count == 0:
        tried = sorted({p for o in outcomes for p in o.tried}) or configured_providers() or ["none configured"]
        warnings.append(
            f"Search round {round_no} returned no new results (providers tried: {', '.join(tried)}). "
            "Free search engines rate-limit heavy use; set TAVILY_API_KEY or BRAVE_API_KEY for reliable search."
        )

    stats = dict(state["stats"])
    timings = dict(stats.get("timings", {}))
    timings[f"search_{round_no}"] = round(time.monotonic() - started, 2)
    stats.update(providers=providers, timings=timings)
    logger.info("[search] round %d: %d new results in %.1fs", round_no, new_count, time.monotonic() - started)
    return {
        "search_results": all_results,
        "iteration": round_no,
        "warnings": warnings,
        "stats": stats,
        "status": "search",
    }
