"""
web_research_agent/state.py
============================
AgentState — the typed dictionary that flows through every node of the graph —
plus the small records it holds.

Field ownership (which node writes which field):
    query, options       → set by runner.py, never changed
    mode, title          → plan (mode resolved from "auto" to a concrete mode)
    sub_queries          → plan
    pending_queries      → plan (round 1), analyze (gap-filling queries for the next round)
    seed_urls            → plan (URLs the user pasted into the question)
    search_results       → search (every hit so far, each tagged with its round and query)
    sources              → read (pages actually read, numbered S1, S2, …)
    failed_urls          → read (pages that could not be fetched, never retried)
    analysis             → analyze (structured findings, gaps, contradictions)
    needs_more, iteration→ analyze / search (loop control)
    report               → write_report
    further_reading      → write_report (relevant hits that were not read)
    suggested_questions  → analyze
    warnings             → any node (shown to the user, e.g. "search returned nothing")
    stats                → any node (timings, providers used)
"""

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, TypedDict
from urllib.parse import urlparse

from app.web_research_agent.config import DEFAULT_DEPTH, DEPTHS, TIME_RANGES


# ---------------------------------------------------------------------------
# Records
# ---------------------------------------------------------------------------

@dataclass
class SearchResult:
    """One hit from a web, news or academic search."""
    title: str
    url: str
    snippet: str                 # search-engine summary, or the abstract for papers
    provider: str = "web"        # which engine found it (tavily, ddgs, openalex, …)
    kind: str = "web"            # web | news | paper
    published: str = ""
    authors: List[str] = field(default_factory=list)
    venue: str = ""
    year: Optional[int] = None
    citations: Optional[int] = None
    pdf_url: str = ""
    query: str = ""              # the query that found it
    query_idx: int = 0           # index of that query within its round
    round: int = 1
    rank: int = 0                # position in that query's result list


@dataclass
class Source:
    """A page or paper the agent actually read. Reports cite these as [S1], [S2], …"""
    id: str
    url: str
    title: str
    site: str
    kind: str                    # web | news | paper | pdf
    text: str                    # extracted readable text
    word_count: int
    published: str = ""
    authors: List[str] = field(default_factory=list)
    venue: str = ""
    year: Optional[int] = None
    citations: Optional[int] = None
    query: str = ""
    round: int = 1
    seed: bool = False           # the user pasted this URL / it is the paper being studied
    abstract_only: bool = False  # full text could not be fetched; only the abstract was read

    def card(self) -> Dict[str, Any]:
        """JSON-safe summary for the frontend (everything except the full text)."""
        d = asdict(self)
        d.pop("text")
        return d


def site_of(url: str) -> str:
    try:
        host = urlparse(url).netloc.lower()
    except ValueError:
        return ""
    return host[4:] if host.startswith("www.") else host


# ---------------------------------------------------------------------------
# Options chosen by the user
# ---------------------------------------------------------------------------

MODES = ("auto", "general", "paper", "compare", "news", "explain")


def _clean_domains(domains: Any) -> List[str]:
    if isinstance(domains, str):
        domains = domains.split(",")
    out: List[str] = []
    for d in domains or []:
        d = str(d).strip().lower()
        if not d:
            continue
        if "://" in d:
            d = site_of(d)
        d = d.removeprefix("www.").strip("/ ")
        if d and len(d) <= 100 and d not in out:
            out.append(d)
    return out[:10]


@dataclass
class ResearchOptions:
    mode: str = "auto"
    depth: str = DEFAULT_DEPTH
    time_range: str = "any"
    include_domains: List[str] = field(default_factory=list)
    exclude_domains: List[str] = field(default_factory=list)
    academic: bool = False       # also search scholarly indexes (always on in paper mode)

    @classmethod
    def build(cls, mode: str = "auto", depth: str = DEFAULT_DEPTH, time_range: str = "any",
              include_domains: Any = None, exclude_domains: Any = None,
              academic: bool = False) -> "ResearchOptions":
        """Normalise user input; unknown values fall back to defaults instead of failing."""
        return cls(
            mode=mode if mode in MODES else "auto",
            depth=depth if depth in DEPTHS else DEFAULT_DEPTH,
            time_range=time_range if time_range in TIME_RANGES else "any",
            include_domains=_clean_domains(include_domains),
            exclude_domains=_clean_domains(exclude_domains),
            academic=bool(academic),
        )

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


# ---------------------------------------------------------------------------
# AgentState
# ---------------------------------------------------------------------------

class AgentState(TypedDict):
    # Input
    query: str
    options: Dict[str, Any]

    # Plan
    mode: str
    title: str
    sub_queries: List[str]
    pending_queries: List[str]
    seed_urls: List[str]

    # Search / read
    search_results: List[SearchResult]
    sources: List[Source]
    failed_urls: List[str]

    # Analyze
    analysis: Dict[str, Any]
    needs_more: bool
    iteration: int

    # Output
    report: str
    further_reading: List[Dict[str, Any]]
    suggested_questions: List[str]

    # Metadata
    warnings: List[str]
    stats: Dict[str, Any]
    status: str
    error: Optional[str]


def initial_state(query: str, options: Optional[ResearchOptions] = None) -> AgentState:
    """A fresh state for a new research job; every field starts empty so nodes never see KeyError."""
    opts = options or ResearchOptions()
    return AgentState(
        query=query,
        options=opts.to_dict(),
        mode=opts.mode,
        title="",
        sub_queries=[],
        pending_queries=[],
        seed_urls=[],
        search_results=[],
        sources=[],
        failed_urls=[],
        analysis={},
        needs_more=False,
        iteration=0,
        report="",
        further_reading=[],
        suggested_questions=[],
        warnings=[],
        stats={"providers": {}, "timings": {}},
        status="starting",
        error=None,
    )
