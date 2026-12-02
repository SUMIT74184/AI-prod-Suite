"""
nodes/read.py
=============
Node 3: choose which hits to read, fetch them in parallel, and number them as
sources (S1, S2, …).

Selection order:
    1. seed URLs the user pasted (round 1)
    2. in paper mode, the paper being studied (matched by title)
    3. round-robin across this round's queries — the best hit of every angle
       before the second-best of any — with at most two pages per site

A few more pages than needed are fetched at once, because some always fail
(paywalls, timeouts, bot walls). The first N that succeed, in priority order,
become sources. A paper whose full text can't be fetched still contributes its
abstract, marked "abstract only".
"""

import logging
import math
import re
import time
from collections import defaultdict
from typing import Dict, List, Tuple

from app.web_research_agent.config import MAX_PAGES_PER_DOMAIN, depth_for
from app.web_research_agent.llm import check_cancel, emit
from app.web_research_agent.state import AgentState, SearchResult, Source, site_of
from app.web_research_agent.tools import FetchedPage, fetch_many
from app.web_research_agent.tools.common import canonical_url

logger = logging.getLogger(__name__)

MIN_WORDS_PAGE = 80
MIN_WORDS_ABSTRACT = 40


def _norm(t: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", t.lower()).strip()


def select_candidates(state: AgentState, n: int) -> List[Tuple[SearchResult, bool]]:
    """Hits to fetch this round in priority order, as (result, is_seed) pairs."""
    round_no = state["iteration"]
    done = {canonical_url(s.url) for s in state["sources"]} | {canonical_url(u) for u in state["failed_urls"]}
    picked: List[Tuple[SearchResult, bool]] = []
    taken = set()

    def take(r: SearchResult, seed: bool) -> None:
        key = canonical_url(r.url)
        if key not in done and key not in taken:
            taken.add(key)
            picked.append((r, seed))

    if round_no == 1:
        for url in state["seed_urls"]:
            take(SearchResult(title=url, url=url, snippet="", provider="user"), True)
        paper_title = _norm(state["stats"].get("paper_title") or "")
        if paper_title:
            for r in state["search_results"]:
                if r.kind == "paper" and (paper_title in _norm(r.title) or _norm(r.title) in paper_title):
                    take(r, True)
                    break
    n_seeds = len(picked)

    # Round-robin over the queries of this round
    groups: Dict[int, List[SearchResult]] = defaultdict(list)
    for r in state["search_results"]:
        if r.round == round_no and canonical_url(r.url) not in done:
            groups[r.query_idx].append(r)
    for g in groups.values():
        g.sort(key=lambda r: r.rank)

    per_site: Dict[str, int] = defaultdict(int)
    for r, _ in picked:
        per_site[site_of(r.url)] += 1
    overflow: List[SearchResult] = []
    want = n + max(2, math.ceil(n / 2))          # over-fetch: some pages always fail
    level = 0
    while len(picked) - n_seeds < want and any(level < len(g) for g in groups.values()):
        for idx in sorted(groups):
            g = groups[idx]
            if level >= len(g):
                continue
            r = g[level]
            site = site_of(r.url)
            if per_site[site] >= MAX_PAGES_PER_DOMAIN:
                overflow.append(r)
                continue
            before = len(picked)
            take(r, False)
            if len(picked) > before:
                per_site[site] += 1
            if len(picked) - n_seeds >= want:
                break
        level += 1
    for r in overflow:   # not enough variety: allow more pages from the same sites
        if len(picked) - n_seeds >= want:
            break
        take(r, False)
    return picked


def _to_source(sid: str, r: SearchResult, page: FetchedPage, seed: bool, round_no: int) -> Source:
    is_paper = r.kind == "paper"
    # Search-engine titles are cleaner than <title> tags; pasted URLs only have the page's own title
    title = (page.title or r.url) if r.provider == "user" else (r.title or page.title)
    return Source(
        id=sid, url=r.url, title=title or r.url, site=site_of(r.url),
        kind="paper" if is_paper else ("pdf" if page.kind == "pdf" else r.kind),
        text=page.text, word_count=page.word_count,
        published=r.published or page.published, authors=r.authors or page.authors,
        venue=r.venue, year=r.year, citations=r.citations, query=r.query, round=round_no, seed=seed,
    )


def _abstract_source(sid: str, r: SearchResult, seed: bool, round_no: int) -> Source:
    text = f"{r.title}\n\nAbstract: {r.snippet}"
    return Source(
        id=sid, url=r.url, title=r.title, site=site_of(r.url), kind="paper", text=text,
        word_count=len(text.split()), published=r.published, authors=r.authors, venue=r.venue,
        year=r.year, citations=r.citations, query=r.query, round=round_no, seed=seed, abstract_only=True,
    )


def read_node(state: AgentState, config=None) -> dict:
    started = time.monotonic()
    round_no = state["iteration"]
    depth = depth_for(state["options"].get("depth", "standard"))
    n = depth.pages_first if round_no == 1 else depth.pages_followup
    check_cancel(config)

    candidates = select_candidates(state, n)
    # Papers: fetch the open-access PDF when there is one
    fetch_url = {id(r): (r.pdf_url or r.url) for r, _ in candidates}
    urls = list(dict.fromkeys(fetch_url.values()))
    logger.info("[read] round %d: fetching %d candidates for %d slots", round_no, len(urls), n)

    progress = {"done": 0}

    def on_done(page: FetchedPage) -> None:
        progress["done"] += 1
        emit({"stage": "read", "message": f"Read {progress['done']}/{len(urls)} · {site_of(page.url)}",
              "done": progress["done"], "total": len(urls),
              "page": {"title": page.title[:140], "site": site_of(page.url), "words": page.word_count,
                       "ok": page.ok and page.word_count >= MIN_WORDS_ABSTRACT}})

    emit({"stage": "read", "message": f"Fetching {len(urls)} pages in parallel…", "done": 0, "total": len(urls)})
    pages = fetch_many(urls, on_done=on_done)
    check_cancel(config)

    sources = list(state["sources"])
    failed = list(state["failed_urls"])
    seen = {canonical_url(s.url) for s in sources}
    accepted = 0
    for r, seed in candidates:
        if not seed and accepted >= n:
            break
        page = pages.get(fetch_url[id(r)])
        sid = f"S{len(sources) + 1}"
        src = None
        if page and page.ok and page.word_count >= MIN_WORDS_PAGE:
            final_key = canonical_url(page.final_url or r.url)
            if final_key in seen and final_key != canonical_url(r.url):
                continue        # redirected to a page we already have
            src = _to_source(sid, r, page, seed, round_no)
            seen.add(final_key)
        elif r.kind == "paper" and len(r.snippet.split()) >= MIN_WORDS_ABSTRACT:
            src = _abstract_source(sid, r, seed, round_no)
        else:
            failed.append(r.url)
            continue
        seen.add(canonical_url(r.url))
        sources.append(src)
        if not seed:
            accepted += 1

    new_sources = sources[len(state["sources"]):]
    warnings = list(state["warnings"])
    if not new_sources and candidates:
        warnings.append(f"None of the {len(urls)} pages in round {round_no} could be read "
                        "(blocked, paywalled or timed out).")

    stats = dict(state["stats"])
    stats["timings"] = {**stats.get("timings", {}), f"read_{round_no}": round(time.monotonic() - started, 2)}
    stats["pages_attempted"] = stats.get("pages_attempted", 0) + len(urls)
    logger.info("[read] round %d: %d new sources (total %d) in %.1fs",
                round_no, len(new_sources), len(sources), time.monotonic() - started)
    return {"sources": sources, "failed_urls": failed, "warnings": warnings, "stats": stats, "status": "read"}
