"""
web_research_agent/config.py
============================
Tunable limits for the research agent, grouped by research depth.

Every number that decides how much the agent searches, reads or sends to the
LLM lives here, so the trade-off between speed and thoroughness is in one place.
"""

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Depth:
    sub_queries: int        # how many angles the planner splits the question into
    results_per_query: int  # search hits requested per query
    pages_first: int        # pages read in the first round
    pages_followup: int     # pages read in each gap-filling round
    max_rounds: int         # search → read → analyze rounds (1 = no gap filling)
    analyze_chars: int      # source text sent to the analyze step
    report_chars: int       # source text sent to the report writer


# Hard cap on source text per LLM call, whatever the depth: keeps prompts inside
# the context window of smaller models. Override with WEB_RESEARCH_MAX_CONTEXT_CHARS.
MAX_CONTEXT_CHARS = int(os.environ.get("WEB_RESEARCH_MAX_CONTEXT_CHARS", "90000"))

DEPTHS = {
    "quick":    Depth(sub_queries=3, results_per_query=5, pages_first=5,  pages_followup=0,
                      max_rounds=1, analyze_chars=12000, report_chars=30000),
    "standard": Depth(sub_queries=4, results_per_query=6, pages_first=8,  pages_followup=4,
                      max_rounds=2, analyze_chars=20000, report_chars=60000),
    "deep":     Depth(sub_queries=6, results_per_query=8, pages_first=12, pages_followup=6,
                      max_rounds=3, analyze_chars=28000, report_chars=90000),
}
DEFAULT_DEPTH = "standard"

TIME_RANGES = ("any", "day", "week", "month", "year")

# Characters kept from one fetched page / PDF before passage selection.
MAX_PAGE_CHARS = 60000
# Characters per source kept in saved evidence (used to answer follow-up questions).
EVIDENCE_CHARS_PER_SOURCE = 8000
# At most this many pages from one site in a round, so one domain can't dominate.
MAX_PAGES_PER_DOMAIN = 2

# Network limits
PAGE_FETCH_TIMEOUT = float(os.environ.get("WEB_RESEARCH_FETCH_TIMEOUT", "12"))
FETCH_CONCURRENCY = int(os.environ.get("WEB_RESEARCH_FETCH_CONCURRENCY", "8"))
SEARCH_CONCURRENCY = int(os.environ.get("WEB_RESEARCH_SEARCH_CONCURRENCY", "4"))
SEARCH_TIMEOUT = float(os.environ.get("WEB_RESEARCH_SEARCH_TIMEOUT", "8"))

# LLM call time limits (seconds)
PLAN_TIMEOUT = 60
ANALYZE_TIMEOUT = 120
REPORT_TIMEOUT = 300


def depth_for(name: str) -> Depth:
    return DEPTHS.get(name, DEPTHS[DEFAULT_DEPTH])
