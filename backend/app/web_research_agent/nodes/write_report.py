"""
nodes/write_report.py
=====================
Node 5: write the final report in the structure of the research mode.

The report is streamed to the browser as it is written. Afterwards citations
are checked against the sources that were really read, and the Sources and
Further-reading sections are appended by code.
"""

import json
import logging
import time
from typing import Any, Dict, List

from app.core.llm_client import LLMCancelled
from app.web_research_agent.config import MAX_CONTEXT_CHARS, REPORT_TIMEOUT, depth_for
from app.web_research_agent.evidence import (
    build_context, cited_ids, fix_citations, further_reading, further_reading_markdown,
    sources_markdown, strip_sources_section,
)
from app.web_research_agent.llm import UNTRUSTED_NOTE, call_llm, emit, short_error
from app.web_research_agent.modes import get_mode
from app.web_research_agent.state import AgentState
from app.web_research_agent.tools import terms

logger = logging.getLogger(__name__)

SYSTEM = f"""\
You are an expert research writer. You write structured, rigorous reports from numbered sources.

Rules:
1. Follow the given report structure exactly: same headings, same order, tables where it shows tables.
   Replace every <placeholder>; never leave template text in the report.
2. Every factual claim, number, date or quote must be cited with source ids in square brackets right after
   the claim, e.g. "... grew 40% in 2024 [S3]." Use several ids when sources agree: [S1][S4].
3. Use ONLY the provided sources. If the sources do not cover something the structure asks for, write
   "Not covered by the sources read." for that part — never fill gaps from memory, never invent numbers,
   names, dates or URLs.
4. When sources disagree, say so and attribute each position.
5. Prefer primary sources (papers, official docs, filings) over commentary; note when a claim rests on a
   single weak source.
6. Write clearly for the stated reader: define jargon on first use, use bold for key terms, keep paragraphs short.
7. Do not add a Sources/References section — it is appended automatically.
8. Write in the same language as the research question.
{UNTRUSTED_NOTE}"""


def _analysis_brief(analysis: Dict[str, Any]) -> str:
    if not analysis:
        return "(no prior analysis)"
    brief = {k: analysis.get(k) for k in ("synthesis", "key_points", "contradictions", "gaps") if analysis.get(k)}
    return json.dumps(brief, ensure_ascii=False, indent=1)[:8000]


def _prompt(state: AgentState, context: str) -> str:
    mode = get_mode(state["mode"])
    opts = state["options"]
    scope = []
    if opts.get("time_range", "any") != "any":
        scope.append(f"limited to the past {opts['time_range']}")
    if opts.get("include_domains"):
        scope.append("only from " + ", ".join(opts["include_domains"]))
    scope_line = f"Search scope: {'; '.join(scope)}.\n" if scope else ""
    return f"""\
Research question: {state["query"]}
Working title: {state["title"]}
Reader: {mode.reader}
{scope_line}
Analyst notes from reviewing the sources (use to organise; cite the sources, not the notes):
{_analysis_brief(state["analysis"])}

Sources:
{context}

Write the report using exactly this structure:

{mode.template}"""


def _fallback_report(state: AgentState, reason: str) -> str:
    """A plain report from the analysis, used if the writer call fails."""
    a = state["analysis"] or {}
    lines = [f"# {state['title'] or state['query']}", "",
             f"> The full report could not be generated ({reason}). Below are the analysed findings.", ""]
    if a.get("synthesis"):
        lines += ["## Summary", "", a["synthesis"], ""]
    if a.get("key_points"):
        lines += ["## Key findings", ""]
        lines += [f"- {p['point']} " + "".join(f"[{s}]" for s in p.get("sources", [])) for p in a["key_points"]]
        lines.append("")
    if a.get("gaps"):
        lines += ["## Gaps & open questions", ""] + [f"- {g}" for g in a["gaps"]] + [""]
    return "\n".join(lines)


def write_report_node(state: AgentState, config=None) -> dict:
    started = time.monotonic()
    depth = depth_for(state["options"].get("depth", "standard"))
    sources = state["sources"]
    q_terms = terms(state["query"] + " " + " ".join(state["sub_queries"]))
    context = build_context(sources, q_terms, min(depth.report_chars, MAX_CONTEXT_CHARS))
    emit({"stage": "write_report", "message": f"Writing the {get_mode(state['mode']).label.lower()}…"})

    # Stream the draft to the browser in small batches
    buf: List[str] = []
    last = [time.monotonic()]

    def on_chunk(chunk: str) -> None:
        buf.append(chunk)
        if time.monotonic() - last[0] > 0.35 or sum(map(len, buf)) > 400:
            emit({"stage": "report_delta", "text": "".join(buf)})
            buf.clear()
            last[0] = time.monotonic()

    warnings = list(state["warnings"])
    error = None
    failed = False
    try:
        body = call_llm(_prompt(state, context), system=SYSTEM, config=config, timeout=REPORT_TIMEOUT,
                        on_chunk=on_chunk)
        if buf:
            emit({"stage": "report_delta", "text": "".join(buf)})
        if len(body) < 200:
            raise RuntimeError("the model returned an almost empty report")
    except LLMCancelled:
        raise
    except Exception as exc:
        logger.error("[write_report] failed: %s", exc)
        failed = True
        body = _fallback_report(state, short_error(exc))
        warnings.append(f"Report writing failed ({short_error(exc)}); showing the analysed findings instead.")
        if not state["analysis"].get("key_points"):
            error = f"Report generation failed: {short_error(exc)}"

    valid = {s.id for s in sources}
    body = fix_citations(strip_sources_section(body), valid)
    cited = cited_ids(body)
    read_urls = {s.url for s in sources}
    extra = further_reading(state["search_results"], read_urls)
    parts = [body]
    if sources:
        parts.append(sources_markdown(sources, cited))
    if extra:
        parts.append(further_reading_markdown(extra))
    report = "\n\n".join(parts) + "\n"

    if sources and not cited and not failed:
        warnings.append("The report contains no source citations — treat its claims with caution.")
    if not sources:
        warnings.append("No sources could be read, so this report is not grounded in web evidence.")

    stats = dict(state["stats"])
    stats["timings"] = {**stats.get("timings", {}), "write_report": round(time.monotonic() - started, 2)}
    stats["cited_sources"] = len(cited)
    logger.info("[write_report] %d chars, %d/%d sources cited", len(report), len(cited), len(sources))
    update = {"report": report, "further_reading": extra, "warnings": warnings, "stats": stats,
              "status": "complete"}
    if error:
        update["error"] = error
    return update
