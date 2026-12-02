"""
streaming/insights.py
=====================
Helpers that pull small previews out of node outputs for the live UI.
"""

from typing import Any, Dict, List
from urllib.parse import urlparse


def extract_top_results(search_results: list, limit: int = 5) -> List[Dict[str, Any]]:
    """Best-ranked hits first, across all queries of the round."""
    ranked = sorted(search_results, key=lambda r: (getattr(r, "rank", 0), getattr(r, "query_idx", 0)))
    return [{
        "title": getattr(r, "title", ""),
        "url": getattr(r, "url", ""),
        "snippet": (getattr(r, "snippet", "") or "")[:160],
        "kind": getattr(r, "kind", "web"),
        "provider": getattr(r, "provider", ""),
    } for r in ranked[:limit]]


def extract_new_domains(urls: List[str]) -> List[str]:
    domains = set()
    for url in urls:
        try:
            host = urlparse(url).netloc.lower()
        except ValueError:
            continue
        if host:
            domains.add(host.removeprefix("www."))
    return sorted(domains)


def detect_report_sections(report: str) -> List[str]:
    """Markdown headings (# and ##) of the report, outside code fences."""
    sections, in_fence = [], False
    for line in report.splitlines():
        s = line.strip()
        if s.startswith("```"):
            in_fence = not in_fence
        elif not in_fence and s.startswith("## "):
            sections.append(s[3:].strip())
        elif not in_fence and s.startswith("# "):
            sections.append(s[2:].strip())
    return sections
