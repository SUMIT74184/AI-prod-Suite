"""
web_research_agent/evidence.py
==============================
Turning read sources into LLM context, and keeping citations honest.

Every source the agent reads gets a stable id (S1, S2, …). The writer may only
cite those ids, and after writing:
    • citation variants ("[Source 3]", "[S1, S2]") are normalised to [S3], [S1][S2]
    • citations of ids that don't exist are removed
    • the "Sources" section is built from the real list by code, not by the LLM,
      so every listed source was actually read and every [S#] resolves.
"""

import re
from typing import Any, Dict, Iterable, List, Sequence, Set

from app.web_research_agent.config import EVIDENCE_CHARS_PER_SOURCE
from app.web_research_agent.state import SearchResult, Source, site_of
from app.web_research_agent.tools.ranking import select_passages


def describe(s: Source) -> str:
    bits = [s.site]
    if s.published:
        bits.append(s.published[:10])
    if s.kind in ("paper", "pdf"):
        if s.authors:
            bits.append(", ".join(s.authors[:3]) + (" et al." if len(s.authors) > 3 else ""))
        if s.venue:
            bits.append(s.venue)
        if s.year and not s.published:
            bits.append(str(s.year))
        if s.citations is not None:
            bits.append(f"{s.citations} citations")
    if s.abstract_only:
        bits.append("abstract only")
    return " · ".join(b for b in bits if b)


def _weight(s: Source) -> float:
    if s.seed:
        return 3.0
    if s.kind in ("paper", "pdf"):
        return 1.5
    return 1.0


def build_context(sources: Sequence[Source], query_terms: Sequence[str], budget: int) -> str:
    """Source blocks for a prompt, each trimmed to its share of `budget` by relevance."""
    if not sources:
        return "(no sources could be read)"
    total_w = sum(_weight(s) for s in sources)
    blocks = []
    for s in sources:
        share = max(1200, int(budget * _weight(s) / total_w))
        body = select_passages(s.text, query_terms, share)
        blocks.append(
            f'<source id="{s.id}">\n{s.id}: {s.title}\n{describe(s)}\nURL: {s.url}\n\n{body}\n</source>'
        )
    return "\n\n".join(blocks)


def snippets_context(results: Iterable[SearchResult], read_urls: Set[str], limit: int = 12) -> str:
    """Search snippets of results that were not read: weak hints for spotting gaps."""
    lines = []
    for r in results:
        if r.url in read_urls or not r.snippet:
            continue
        lines.append(f"- {r.title} ({site_of(r.url)}): {r.snippet[:240]}")
        if len(lines) >= limit:
            break
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Citations
# ---------------------------------------------------------------------------

_SOURCE_WORD = re.compile(r"\[(?:sources?|src|ref)\.?\s*((?:S?\d+\s*(?:[,;]|and|&)?\s*)+)\]", re.I)
_MULTI = re.compile(r"\[\s*(S\d+(?:\s*(?:[,;]|and|&)\s*S\d+)+)\s*\]", re.I)
_RANGE = re.compile(r"\[\s*S(\d+)\s*[-–]\s*S?(\d+)\s*\]", re.I)
_CITE = re.compile(r"\[S(\d+)\]")


def normalise_citations(text: str) -> str:
    def nums(group: str) -> List[str]:
        return re.findall(r"\d+", group)

    text = _SOURCE_WORD.sub(lambda m: "".join(f"[S{n}]" for n in nums(m.group(1))), text)
    text = _RANGE.sub(lambda m: "".join(f"[S{n}]" for n in range(int(m.group(1)), int(m.group(2)) + 1))
                      if 0 < int(m.group(2)) - int(m.group(1)) < 10 else m.group(0), text)
    text = _MULTI.sub(lambda m: "".join(f"[S{n}]" for n in nums(m.group(1))), text)
    text = re.sub(r"\[s(\d+)\]", r"[S\1]", text)
    return text


def fix_citations(text: str, valid_ids: Set[str]) -> str:
    """Normalise citation forms and drop citations of sources that don't exist."""
    text = normalise_citations(text)
    text = _CITE.sub(lambda m: m.group(0) if f"S{m.group(1)}" in valid_ids else "", text)
    return re.sub(r"(\[S\d+\])(?:\1)+", r"\1", text)   # [S1][S1] → [S1]


def cited_ids(text: str) -> List[str]:
    return list(dict.fromkeys(f"S{n}" for n in _CITE.findall(text)))


_TRAILING_SOURCES = re.compile(
    r"\n#{1,3}\s*(?:sources|references|bibliography|works cited|citations)\s*\n.*?(?=\n#{1,2}\s|\Z)",
    re.I | re.S,
)


def strip_sources_section(report: str) -> str:
    """Remove any Sources/References section the model wrote; code appends the real one."""
    return _TRAILING_SOURCES.sub("\n", report).rstrip()


def sources_markdown(sources: Sequence[Source], cited: Sequence[str]) -> str:
    cited_set = set(cited)
    lines = ["## Sources", ""]
    for s in sources:
        mark = "" if s.id in cited_set else " *(read, not cited)*"
        lines.append(f"- **[{s.id}]** [{s.title}]({s.url}) — {describe(s)}{mark}")
    return "\n".join(lines)


def further_reading(results: Sequence[SearchResult], read_urls: Set[str], limit: int = 8) -> List[Dict[str, Any]]:
    """Relevant search hits that were not read, best-ranked first, one per site."""
    picked, sites = [], set()
    for r in sorted(results, key=lambda r: (r.rank, r.round, r.query_idx)):
        site = site_of(r.url)
        if r.url in read_urls or site in sites:
            continue
        sites.add(site)
        picked.append({"title": r.title, "url": r.url, "site": site, "snippet": r.snippet[:200],
                       "kind": r.kind, "published": r.published})
        if len(picked) >= limit:
            break
    return picked


def further_reading_markdown(items: Sequence[Dict[str, Any]]) -> str:
    if not items:
        return ""
    lines = ["## Further reading (found, not analysed)", ""]
    lines += [f"- [{i['title']}]({i['url']}) — {i['site']}" for i in items]
    return "\n".join(lines)


def evidence_payload(sources: Sequence[Source], query_terms: Sequence[str]) -> List[Dict[str, Any]]:
    """Source cards plus their most relevant text, saved to answer follow-up questions later."""
    out = []
    for s in sources:
        card = s.card()
        card["text"] = select_passages(s.text, query_terms, EVIDENCE_CHARS_PER_SOURCE)
        out.append(card)
    return out


def source_from_evidence(d: Dict[str, Any]) -> Source:
    fields = {k: d.get(k) for k in Source.__dataclass_fields__ if k in d}
    fields.setdefault("text", "")
    fields.setdefault("word_count", len((fields.get("text") or "").split()))
    fields.setdefault("site", site_of(d.get("url", "")))
    fields.setdefault("kind", "web")
    fields.setdefault("title", d.get("url", ""))
    for k in ("authors",):
        fields[k] = fields.get(k) or []
    return Source(**fields)
