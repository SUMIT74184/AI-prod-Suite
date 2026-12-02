"""
tools/search_engine.py
======================
Web search through a chain of providers, fastest and most reliable first.

Why a chain?
    Free search (DuckDuckGo scraping) is rate-limited without warning: in testing,
    about half of the queries came back empty with no error. A report built on an
    empty search is just the LLM's memory with citations. So each query tries the
    configured providers in order and falls back to the next one when a provider
    errors or returns nothing.

Providers (set the env var to enable; the order is WEB_SEARCH_PROVIDERS):
    tavily     TAVILY_API_KEY       built for agents, ~1 s, native date/domain filters
    brave      BRAVE_API_KEY        independent index, ~1 s, free tier
    searxng    SEARXNG_URL          self-hosted metasearch, no key
    ddgs       (no key)             free metasearch over several engines, 2–5 s
    duckduckgo (no key)             legacy duckduckgo_search package, last resort

Speed:
    • queries run in parallel (WEB_RESEARCH_SEARCH_CONCURRENCY, default 4)
    • results are cached for 15 minutes, so re-runs and follow-ups are instant
    • a provider that fails twice in a row is skipped for 2 minutes
"""

import logging
import os
import re
import threading
import warnings
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence, Tuple

import httpx

from app.web_research_agent.config import SEARCH_CONCURRENCY, SEARCH_TIMEOUT
from app.web_research_agent.state import SearchResult, site_of
from app.web_research_agent.tools.common import (
    TTLCache, USER_AGENT, breaker, domain_matches,
)

logger = logging.getLogger(__name__)
# duckduckgo_search calls warnings.simplefilter("always") — process-wide — every time a
# client is created, then warns that it was renamed. Clients are created under this lock
# inside catch_warnings(), which restores the global filters afterwards.
_legacy_lock = threading.Lock()

_cache = TTLCache(maxsize=512, ttl=900)
_TAG = re.compile(r"<[^>]+>")
_TIME_CODES = {"day": "d", "week": "w", "month": "m", "year": "y"}


@dataclass
class SearchRequest:
    query: str
    max_results: int = 6
    time_range: str = "any"            # any | day | week | month | year
    news: bool = False
    include_domains: Sequence[str] = ()
    exclude_domains: Sequence[str] = ()


@dataclass
class SearchOutcome:
    results: List[SearchResult]
    provider: str = ""                  # provider that answered ("" when none did)
    tried: List[str] = field(default_factory=list)
    error: str = ""


def _clean(text: str) -> str:
    return _TAG.sub("", text or "").strip()


def _with_site_operators(req: SearchRequest) -> str:
    """Express domain filters as search operators, for providers without native filters."""
    q = req.query
    if req.include_domains:
        sites = " OR ".join(f"site:{d}" for d in req.include_domains)
        q = f"{q} ({sites})" if len(req.include_domains) > 1 else f"{q} {sites}"
    for d in req.exclude_domains:
        q += f" -site:{d}"
    return q


# ---------------------------------------------------------------------------
# Providers. Each returns raw SearchResults or raises; empty list = nothing found.
# ---------------------------------------------------------------------------

def _tavily(req: SearchRequest) -> List[SearchResult]:
    body = {
        "query": req.query,
        "max_results": min(req.max_results, 20),
        "topic": "news" if req.news else "general",
        "search_depth": "basic",
    }
    if req.time_range in _TIME_CODES:
        body["time_range"] = req.time_range
    if req.include_domains:
        body["include_domains"] = list(req.include_domains)
    if req.exclude_domains:
        body["exclude_domains"] = list(req.exclude_domains)
    r = httpx.post("https://api.tavily.com/search", json=body, timeout=SEARCH_TIMEOUT,
                   headers={"Authorization": f"Bearer {os.environ['TAVILY_API_KEY']}"})
    r.raise_for_status()
    return [SearchResult(title=x.get("title") or x.get("url", ""), url=x.get("url", ""),
                         snippet=_clean(x.get("content", ""))[:600], provider="tavily",
                         kind="news" if req.news else "web", published=x.get("published_date") or "")
            for x in r.json().get("results", []) if x.get("url")]


def _brave(req: SearchRequest) -> List[SearchResult]:
    path = "news" if req.news else "web"
    params = {"q": _with_site_operators(req), "count": min(req.max_results, 20)}
    if req.time_range in _TIME_CODES:
        params["freshness"] = "p" + _TIME_CODES[req.time_range]
    r = httpx.get(f"https://api.search.brave.com/res/v1/{path}/search", params=params, timeout=SEARCH_TIMEOUT,
                  headers={"X-Subscription-Token": os.environ["BRAVE_API_KEY"], "Accept": "application/json"})
    r.raise_for_status()
    data = r.json()
    items = data.get("results", []) if req.news else data.get("web", {}).get("results", [])
    return [SearchResult(title=_clean(x.get("title", "")), url=x.get("url", ""),
                         snippet=_clean(x.get("description", ""))[:600], provider="brave",
                         kind="news" if req.news else "web", published=x.get("page_age") or x.get("age") or "")
            for x in items if x.get("url")]


def _searxng(req: SearchRequest) -> List[SearchResult]:
    params = {"q": _with_site_operators(req), "format": "json"}
    if req.news:
        params["categories"] = "news"
    if req.time_range in _TIME_CODES:
        params["time_range"] = req.time_range
    base = os.environ["SEARXNG_URL"].rstrip("/")
    r = httpx.get(f"{base}/search", params=params, timeout=SEARCH_TIMEOUT, headers={"User-Agent": USER_AGENT})
    r.raise_for_status()
    return [SearchResult(title=_clean(x.get("title", "")), url=x.get("url", ""),
                         snippet=_clean(x.get("content", ""))[:600], provider="searxng",
                         kind="news" if req.news else "web", published=x.get("publishedDate") or "")
            for x in r.json().get("results", [])[: req.max_results] if x.get("url")]


def _ddg_rows(rows: list, provider: str, news: bool) -> List[SearchResult]:
    out = []
    for x in rows or []:
        url = x.get("href") or x.get("url") or ""
        if url:
            out.append(SearchResult(title=_clean(x.get("title", "")) or url, url=url,
                                    snippet=_clean(x.get("body", ""))[:600], provider=provider,
                                    kind="news" if news else "web", published=x.get("date") or ""))
    return out


def _ddgs(req: SearchRequest) -> List[SearchResult]:
    from ddgs import DDGS
    from ddgs.exceptions import DDGSException

    kwargs = {"max_results": req.max_results}
    if req.time_range in _TIME_CODES:
        kwargs["timelimit"] = _TIME_CODES[req.time_range]
    client = DDGS(timeout=int(SEARCH_TIMEOUT))
    try:
        rows = (client.news if req.news else client.text)(_with_site_operators(req), **kwargs)
    except DDGSException as exc:
        if "no results" in str(exc).lower():
            return []
        raise
    return _ddg_rows(rows, "ddgs", req.news)


def _duckduckgo_legacy(req: SearchRequest) -> List[SearchResult]:
    q = _with_site_operators(req)
    timelimit = _TIME_CODES.get(req.time_range)
    with _legacy_lock, warnings.catch_warnings(record=True):
        from duckduckgo_search import DDGS
        client = DDGS(timeout=int(SEARCH_TIMEOUT))
    with client:
        if req.news:
            return _ddg_rows(client.news(q, timelimit=timelimit, max_results=req.max_results), "duckduckgo", True)
        # The "auto" backend often returns nothing; "html" is more dependable. Try both.
        for backend in ("html", "auto"):
            rows = client.text(q, timelimit=timelimit, backend=backend, max_results=req.max_results)
            if rows:
                return _ddg_rows(rows, "duckduckgo", False)
    return []


def _ddgs_installed() -> bool:
    try:
        import ddgs  # noqa: F401
        return True
    except ImportError:
        return False


def _legacy_installed() -> bool:
    import importlib.util
    return importlib.util.find_spec("duckduckgo_search") is not None


# name → (search function, "is it usable?" check)
PROVIDERS: Dict[str, Tuple[Callable[[SearchRequest], List[SearchResult]], Callable[[], bool]]] = {
    "tavily": (_tavily, lambda: bool(os.environ.get("TAVILY_API_KEY", "").strip())),
    "brave": (_brave, lambda: bool(os.environ.get("BRAVE_API_KEY", "").strip())),
    "searxng": (_searxng, lambda: bool(os.environ.get("SEARXNG_URL", "").strip())),
    "ddgs": (_ddgs, _ddgs_installed),
    "duckduckgo": (_duckduckgo_legacy, _legacy_installed),
}
DEFAULT_ORDER = "tavily,brave,searxng,ddgs,duckduckgo"


def configured_providers() -> List[str]:
    """Usable providers in the order they will be tried."""
    order = os.environ.get("WEB_SEARCH_PROVIDERS", DEFAULT_ORDER)
    names = [n.strip() for n in order.split(",") if n.strip() in PROVIDERS]
    return [n for n in names if PROVIDERS[n][1]()]


def _post_filter(results: List[SearchResult], req: SearchRequest) -> List[SearchResult]:
    out, seen = [], set()
    for r in results:
        host = site_of(r.url)
        if req.exclude_domains and domain_matches(host, req.exclude_domains):
            continue
        if req.include_domains and not domain_matches(host, req.include_domains):
            continue
        if r.url in seen:
            continue
        seen.add(r.url)
        out.append(r)
    return out[: req.max_results]


def search(req: SearchRequest) -> SearchOutcome:
    """Run one query through the provider chain. Never raises."""
    key = (req.query, req.max_results, req.time_range, req.news,
           tuple(req.include_domains), tuple(req.exclude_domains))
    cached = _cache.get(key)
    if cached is not None:
        return cached

    outcome = SearchOutcome(results=[])
    errors = []
    for name in configured_providers():
        if not breaker.available(name):
            continue
        outcome.tried.append(name)
        fn = PROVIDERS[name][0]
        try:
            results = _post_filter(fn(req), req)
        except Exception as exc:  # network errors, rate limits, provider changes
            breaker.failure(name)
            errors.append(f"{name}: {type(exc).__name__}")
            logger.warning("Search provider %s failed for %r: %s", name, req.query, exc)
            continue
        if results:
            breaker.success(name)
            outcome.results, outcome.provider = results, name
            break
        # "Nothing found" for a news query is plausible; for a web query it usually
        # means the scraper was blocked, so count it against free providers.
        if name in ("ddgs", "duckduckgo") and not req.news:
            breaker.failure(name)

    if not outcome.results and req.news:
        # Few engines have news for niche topics; fall back to a normal web search.
        web = search(SearchRequest(req.query, req.max_results, req.time_range, False,
                                   req.include_domains, req.exclude_domains))
        return web

    outcome.error = "; ".join(errors)
    if outcome.results:
        _cache.put(key, outcome)
    logger.info("Search %r → %d results via %s (tried %s)", req.query, len(outcome.results),
                outcome.provider or "none", ",".join(outcome.tried))
    return outcome


def search_many(requests: List[SearchRequest]) -> List[SearchOutcome]:
    """Run several queries in parallel; outcomes are returned in request order."""
    if not requests:
        return []
    if len(requests) == 1:
        return [search(requests[0])]
    with ThreadPoolExecutor(max_workers=max(1, min(SEARCH_CONCURRENCY, len(requests)))) as pool:
        return list(pool.map(search, requests))


def web_search(query: str, max_results: int = 6) -> List[SearchResult]:
    """Backwards-compatible helper: one query, results only."""
    return search(SearchRequest(query=query, max_results=max_results)).results


def clear_cache() -> None:
    _cache.clear()
