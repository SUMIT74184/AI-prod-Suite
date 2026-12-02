"""
web_research_agent/followup.py
==============================
Answer follow-up questions about a finished research report.

The sources read for the report are kept (their most relevant passages), so a
follow-up is answered from the same evidence in a few seconds, citing the same
[S#] ids as the report. With search_web=True the agent also searches the web for
the new question, reads a few more pages and adds them as new sources (S9, S10, …).
"""

import logging
import threading
from typing import Any, Dict, List, Optional, Sequence, Tuple

from app.web_research_agent.evidence import (
    build_context, cited_ids, evidence_payload, fix_citations, source_from_evidence,
)
from app.web_research_agent.llm import UNTRUSTED_NOTE, call_llm
from app.web_research_agent.state import ResearchOptions, Source, site_of
from app.web_research_agent.tools import SearchRequest, fetch_many, search, terms
from app.web_research_agent.tools.common import canonical_url
from app.web_research_agent.tools.ranking import bm25_scores

logger = logging.getLogger(__name__)

MAX_CONTEXT_SOURCES = 8
CONTEXT_CHARS = 32000
NEW_PAGES = 4

SYSTEM = f"""\
You answer follow-up questions about a research report, using numbered sources.

Rules:
- Answer the question directly first, then give supporting detail.
- Cite every factual claim with source ids right after it, e.g. [S2] or [S1][S5].
- Use ONLY the sources. If they don't answer the question, say exactly what is missing and suggest
  re-asking with web search turned on. Never invent facts, numbers or URLs.
- Use Markdown: short paragraphs, bullet lists, and a table when comparing things.
- Write in the same language as the question.
{UNTRUSTED_NOTE}"""


def _most_relevant(sources: Sequence[Source], q_terms: List[str], keep: int) -> List[Source]:
    if len(sources) <= keep:
        return list(sources)
    scores = bm25_scores([f"{s.title}\n{s.text}" for s in sources], q_terms)
    best = sorted(range(len(sources)), key=lambda i: scores[i], reverse=True)[:keep]
    return [sources[i] for i in sorted(best)]


def _search_more(question: str, options: ResearchOptions, existing: Sequence[Source]) -> List[Source]:
    outcome = search(SearchRequest(question, max_results=8, time_range=options.time_range,
                                   include_domains=options.include_domains, exclude_domains=options.exclude_domains))
    have = {canonical_url(s.url) for s in existing}
    candidates = [r for r in outcome.results if canonical_url(r.url) not in have][: NEW_PAGES + 3]
    pages = fetch_many([r.url for r in candidates], deadline=25)
    added: List[Source] = []
    for r in candidates:
        page = pages.get(r.url)
        if not page or not page.ok or page.word_count < 80:
            continue
        added.append(Source(
            id=f"S{len(existing) + len(added) + 1}", url=r.url, title=r.title or page.title, site=site_of(r.url),
            kind="pdf" if page.kind == "pdf" else r.kind, text=page.text, word_count=page.word_count,
            published=r.published or page.published, authors=page.authors, query=question, round=0,
        ))
        if len(added) >= NEW_PAGES:
            break
    return added


def answer_followup(question: str, evidence: List[Dict[str, Any]], *, research_query: str = "",
                    history: Sequence[Tuple[str, str]] = (), options: Optional[ResearchOptions] = None,
                    search_web: bool = False, cancel: Optional[threading.Event] = None) -> Dict[str, Any]:
    options = options or ResearchOptions()
    sources = [source_from_evidence(e) for e in evidence if e.get("id")]
    new_sources: List[Source] = []
    if search_web:
        new_sources = _search_more(question, options, sources)
    all_sources = sources + new_sources

    q_terms = terms(question + " " + research_query)
    relevant = _most_relevant(all_sources, q_terms, MAX_CONTEXT_SOURCES)
    # New sources were fetched for this question: always include them
    relevant += [s for s in new_sources if s not in relevant]
    context = build_context(relevant, q_terms, CONTEXT_CHARS)

    past = "\n\n".join(f"Q: {q}\nA: {a[:1500]}" for q, a in list(history)[-3:])
    prompt = f"""\
Original research question: {research_query}

Earlier follow-up questions and answers:
{past or "(none)"}

Sources:
{context}

Follow-up question: {question}"""

    config = {"configurable": {"cancel": cancel or threading.Event()}}
    answer = call_llm(prompt, system=SYSTEM, config=config, timeout=120)
    answer = fix_citations(answer, {s.id for s in all_sources})
    q_terms_new = terms(question)
    return {
        "answer": answer,
        "cited": cited_ids(answer),
        "new_sources": [s.card() for s in new_sources],
        "new_evidence": evidence_payload(new_sources, q_terms_new),
        "searched_web": search_web,
    }
