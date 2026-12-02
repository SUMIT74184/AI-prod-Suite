"""
tools/academic.py
=================
Scholarly search: OpenAlex, arXiv and Semantic Scholar.

These return structured paper records (authors, year, venue, citation count,
abstract, open-access PDF link), which is what someone studying a paper needs
and what a general web search can't give reliably.

    openalex          no key needed; OPENALEX_API_KEY raises the daily budget
    arxiv             no key; preprints in CS, physics, maths, …
    semantic_scholar  works without a key but is heavily rate-limited; set S2_API_KEY

All three run in parallel and share the circuit breaker with web search, so an
index that is down or blocking us costs one timeout, not one per query.
"""

import logging
import os
import re
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from typing import Callable, Dict, List

import httpx

from app.web_research_agent.config import SEARCH_TIMEOUT
from app.web_research_agent.state import SearchResult
from app.web_research_agent.tools.common import TTLCache, breaker

logger = logging.getLogger(__name__)

_cache = TTLCache(maxsize=256, ttl=3600)
_UA = {"User-Agent": "ResearchAgent/2.0 (academic search; python-httpx)"}
_DAYS = {"day": 1, "week": 7, "month": 31, "year": 366}


def _since(time_range: str) -> str:
    days = _DAYS.get(time_range)
    return (date.today() - timedelta(days=days)).isoformat() if days else ""


def _abstract_from_index(inv: Dict[str, List[int]]) -> str:
    """OpenAlex stores abstracts as {word: [positions]}; rebuild the text."""
    if not inv:
        return ""
    words = sorted((pos, w) for w, positions in inv.items() for pos in positions)
    return " ".join(w for _, w in words)


def _openalex(query: str, n: int, time_range: str) -> List[SearchResult]:
    params = {
        "search": query,
        "per-page": n,
        "select": "id,doi,display_name,publication_year,publication_date,cited_by_count,"
                  "primary_location,best_oa_location,authorships,abstract_inverted_index",
    }
    since = _since(time_range)
    if since:
        params["filter"] = f"from_publication_date:{since}"
    if os.environ.get("OPENALEX_API_KEY"):
        params["api_key"] = os.environ["OPENALEX_API_KEY"]
    r = httpx.get("https://api.openalex.org/works", params=params, headers=_UA, timeout=SEARCH_TIMEOUT)
    r.raise_for_status()
    out = []
    for w in r.json().get("results", []):
        loc = w.get("primary_location") or {}
        oa = w.get("best_oa_location") or {}
        url = loc.get("landing_page_url") or (w.get("doi") or "") or w.get("id", "")
        out.append(SearchResult(
            title=w.get("display_name") or "Untitled",
            url=url,
            snippet=_abstract_from_index(w.get("abstract_inverted_index") or {})[:2500],
            provider="openalex", kind="paper",
            published=w.get("publication_date") or "",
            authors=[a.get("author", {}).get("display_name", "") for a in (w.get("authorships") or [])][:8],
            venue=((loc.get("source") or {}).get("display_name") or ""),
            year=w.get("publication_year"),
            citations=w.get("cited_by_count"),
            pdf_url=oa.get("pdf_url") or "",
        ))
    return [x for x in out if x.url]


_ATOM = {"a": "http://www.w3.org/2005/Atom"}


def _arxiv(query: str, n: int, time_range: str) -> List[SearchResult]:
    terms = " AND ".join(f"all:{t}" for t in re.findall(r"[\w\-]+", query)[:8]) or f"all:{query}"
    r = httpx.get("https://export.arxiv.org/api/query", headers=_UA, timeout=SEARCH_TIMEOUT,
                  params={"search_query": terms, "max_results": n, "sortBy": "relevance"})
    r.raise_for_status()
    root = ET.fromstring(r.text)
    since = _since(time_range)
    out = []
    for e in root.findall("a:entry", _ATOM):
        def txt(tag: str) -> str:
            node = e.find(tag, _ATOM)
            return " ".join((node.text or "").split()) if node is not None else ""
        published = txt("a:published")[:10]
        if since and published and published < since:
            continue
        abs_url = txt("a:id").replace("http://", "https://")
        pdf = next((l.get("href", "") for l in e.findall("a:link", _ATOM) if l.get("title") == "pdf"), "")
        out.append(SearchResult(
            title=txt("a:title"), url=abs_url, snippet=txt("a:summary")[:2500],
            provider="arxiv", kind="paper", published=published,
            authors=[" ".join((a.findtext("a:name", "", _ATOM)).split()) for a in e.findall("a:author", _ATOM)][:8],
            venue="arXiv", year=int(published[:4]) if published[:4].isdigit() else None,
            pdf_url=pdf.replace("http://", "https://"),
        ))
    return out


def _semantic_scholar(query: str, n: int, time_range: str) -> List[SearchResult]:
    params = {"query": query, "limit": n,
              "fields": "title,abstract,year,authors,url,venue,citationCount,openAccessPdf,externalIds,publicationDate"}
    since = _since(time_range)
    if since:
        params["publicationDateOrYear"] = f"{since}:"
    headers = dict(_UA)
    if os.environ.get("S2_API_KEY"):
        headers["x-api-key"] = os.environ["S2_API_KEY"]
    r = httpx.get("https://api.semanticscholar.org/graph/v1/paper/search", params=params,
                  headers=headers, timeout=SEARCH_TIMEOUT)
    r.raise_for_status()
    out = []
    for p in r.json().get("data", []) or []:
        ext = p.get("externalIds") or {}
        url = f"https://arxiv.org/abs/{ext['ArXiv']}" if ext.get("ArXiv") else p.get("url", "")
        out.append(SearchResult(
            title=p.get("title") or "Untitled", url=url, snippet=(p.get("abstract") or "")[:2500],
            provider="semantic_scholar", kind="paper", published=p.get("publicationDate") or "",
            authors=[a.get("name", "") for a in (p.get("authors") or [])][:8],
            venue=p.get("venue") or "", year=p.get("year"), citations=p.get("citationCount"),
            pdf_url=((p.get("openAccessPdf") or {}).get("url") or ""),
        ))
    return [x for x in out if x.url]


ACADEMIC: Dict[str, Callable[[str, int, str], List[SearchResult]]] = {
    "openalex": _openalex,
    "arxiv": _arxiv,
    "semantic_scholar": _semantic_scholar,
}


def _norm_title(t: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", t.lower())[:80]


def _one(name: str, query: str, n: int, time_range: str) -> List[SearchResult]:
    key = (name, query, n, time_range)
    hit = _cache.get(key)
    if hit is not None:
        return hit
    if not breaker.available(name):
        return []
    try:
        results = ACADEMIC[name](query, n, time_range)
    except Exception as exc:
        breaker.failure(name)
        logger.warning("Academic search %s failed for %r: %s", name, query, exc)
        return []
    breaker.success(name)
    _cache.put(key, results)
    return results


def academic_search(query: str, max_results: int = 5, time_range: str = "any") -> List[SearchResult]:
    """Search every scholarly index in parallel, merge, and drop duplicate papers."""
    with ThreadPoolExecutor(max_workers=len(ACADEMIC)) as pool:
        batches = list(pool.map(lambda name: _one(name, query, max_results, time_range), ACADEMIC))

    merged: Dict[str, SearchResult] = {}
    # Interleave so each index contributes its best hits first
    for i in range(max(map(len, batches), default=0)):
        for batch in batches:
            if i >= len(batch):
                continue
            r = batch[i]
            key = _norm_title(r.title)
            prev = merged.get(key)
            if prev is None:
                merged[key] = r
                continue
            # Same paper from two indexes: keep the richer record
            prev.snippet = prev.snippet if len(prev.snippet) >= len(r.snippet) else r.snippet
            prev.pdf_url = prev.pdf_url or r.pdf_url
            prev.citations = max(filter(None, [prev.citations, r.citations]), default=None)
            if "arxiv.org" in r.url and "arxiv.org" not in prev.url:
                prev.url = r.url
    return list(merged.values())[: max_results * 2]
