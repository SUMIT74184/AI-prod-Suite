"""
Web Research Agent: search chain, page reading, citations, the research loop,
streaming, cancellation, follow-up questions and the HTTP API.

Search, page fetching and the LLM are replaced with fakes, so these tests run
offline and are deterministic.
"""

import json
import re
import threading

import pytest

from app.web_research_agent import llm as agent_llm
from app.web_research_agent.evidence import (
    cited_ids, fix_citations, sources_markdown, strip_sources_section,
)
from app.web_research_agent.llm import parse_json
from app.web_research_agent.modes import guess_mode, strip_urls
from app.web_research_agent.nodes import read as read_mod
from app.web_research_agent.nodes import search as search_mod
from app.web_research_agent.nodes.read import select_candidates
from app.web_research_agent.state import ResearchOptions, SearchResult, Source, initial_state
from app.web_research_agent.tools import search_engine
from app.web_research_agent.tools.common import breaker, canonical_url
from app.web_research_agent.tools.ranking import select_passages
from app.web_research_agent.tools.scraper import FetchedPage, _extract_html, _extract_pdf, fetch_page
from app.web_research_agent.tools.search_engine import SearchOutcome, SearchRequest


# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------

def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def fake_results(query: str, n: int = 4):
    return [SearchResult(title=f"{query} result {i}", url=f"https://{slug(query)}-{i}.example.com/page",
                         snippet=f"snippet about {query} {i}") for i in range(n)]


def fake_search_many(requests):
    return [SearchOutcome(results=fake_results(r.query), provider="fake", tried=["fake"]) for r in requests]


def fake_fetch_many(urls, on_done=None, deadline=40.0):
    pages = {}
    for u in urls:
        if "-1.example.com" in u:                       # every query's 2nd hit is "paywalled"
            page = FetchedPage(url=u, error="HTTP 403")
        else:
            body = " ".join(f"Evidence sentence {k} about transformers attention from {u}." for k in range(40))
            page = FetchedPage(url=u, final_url=u, title=f"Page {u}", text=body, site=u.split("/")[2])
        pages[u] = page
        if on_done:
            on_done(page)
    return pages


class FakeLLM:
    """Answers by role (recognised from the system prompt), like the real model would."""

    def __init__(self, sufficient_after: int = 2):
        self.calls = []
        self.analyze_calls = 0
        self.sufficient_after = sufficient_after

    def __call__(self, prompt, cancel, model="", timeout=90.0, system="", usage=None, on_chunk=None):
        self.calls.append((system[:40], prompt))
        if cancel.is_set():
            from app.core.llm_client import LLMCancelled
            raise LLMCancelled()
        if "planning step" in system:
            return json.dumps({"mode": "paper", "title": "Transformers study guide", "paper_title": "",
                               "sub_queries": ["alpha angle", "beta angle", "gamma angle"]})
        if "analysis step" in system:
            self.analyze_calls += 1
            done = self.analyze_calls >= self.sufficient_after
            return "Here you go:\n```json\n" + json.dumps({
                "synthesis": "Attention replaces recurrence [S1].",
                "key_points": [{"point": "Self-attention scales well", "sources": ["S1", "S99"]}],
                "contradictions": [], "gaps": [] if done else ["training cost"],
                "follow_up_queries": [] if done else ["gap query"],
                "suggested_questions": ["How is positional encoding done?"],
                "confidence": "high", "sufficient": done,
            }) + "\n```"
        if "research writer" in system:
            report = ("# Transformers — Study Guide\n\n## TL;DR\n- Attention is enough [S1].\n"
                      "- Parallel training [Source 2].\n- Combined claim [S1, S3].\n- Invented [S99].\n\n"
                      "## Key results\nBLEU improved [S2-S3].\n\n## References\n- made up link\n")
            if on_chunk:
                for i in range(0, len(report), 50):
                    on_chunk(report[i:i + 50])
            return report
        if "follow-up questions" in system:
            return "Positional encodings use sinusoids [S1] and newer work [S7], not [S42]."
        raise AssertionError(f"unexpected LLM call: {system[:60]}")


@pytest.fixture
def fakes(monkeypatch):
    llm = FakeLLM()
    monkeypatch.setattr(agent_llm, "generate_text_cancellable", llm)
    monkeypatch.setattr(search_mod, "search_many", fake_search_many)
    monkeypatch.setattr(search_mod, "academic_search", lambda *a, **k: [])
    monkeypatch.setattr(read_mod, "fetch_many", fake_fetch_many)
    breaker.reset()
    return llm


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------

def test_citations_are_normalised_and_invalid_ones_dropped():
    text = "A [Source 2]. B [S1, S3]. C [s4]. D [S2-S4]. E [S99]. F [S1][S1]."
    fixed = fix_citations(text, {"S1", "S2", "S3", "S4"})
    assert fixed == "A [S2]. B [S1][S3]. C [S4]. D [S2][S3][S4]. E . F [S1]."
    assert cited_ids(fixed) == ["S2", "S1", "S3", "S4"]


def test_model_written_sources_section_is_replaced():
    report = "# T\n\n## Findings\nX [S1]\n\n## References\n- fake.com\n- other\n\n## Gaps\n- y\n"
    stripped = strip_sources_section(report)
    assert "fake.com" not in stripped and "## Gaps" in stripped and "## Findings" in stripped
    srcs = [Source("S1", "https://a.org/x", "A", "a.org", "web", "t", 1),
            Source("S2", "https://b.org/y", "B", "b.org", "web", "t", 1)]
    md = sources_markdown(srcs, ["S1"])
    assert "**[S1]** [A](https://a.org/x)" in md
    assert "[S2]** [B](https://b.org/y) — b.org *(read, not cited)*" in md


def test_parse_json_tolerates_fences_and_chatter():
    assert parse_json('Sure!\n```json\n{"a": "x}", "b": [1, {"c": 2}]}\n```\nDone') == {"a": "x}", "b": [1, {"c": 2}]}
    assert parse_json("no json here") is None
    assert parse_json('{"broken": } then {"ok": true}') == {"ok": True}


def test_canonical_url_merges_duplicates():
    assert canonical_url("https://arxiv.org/pdf/1706.03762v7") == canonical_url("http://arxiv.org/abs/1706.03762")
    assert canonical_url("https://www.Example.com/a/?utm_source=x&id=3#top") == "https://example.com/a?id=3"


def test_passage_selection_keeps_relevant_text_within_budget():
    filler = "\n\n".join(f"Paragraph {i} about cooking pasta and tomato sauce recipes." * 8 for i in range(30))
    text = "Intro paragraph of the page.\n\n" + filler + "\n\nThe quantum entanglement result: fidelity 99.2%.\n\n" + filler
    out = select_passages(text, ["quantum", "entanglement", "fidelity"], 2000)
    assert len(out) <= 2000 + 50
    assert out.startswith("Intro paragraph") and "fidelity 99.2%" in out


def test_mode_guess_and_url_stripping():
    assert guess_mode("Explain https://arxiv.org/abs/1706.03762") == "paper"
    assert guess_mode("PostgreSQL vs MySQL for analytics") == "compare"
    assert guess_mode("latest news on EU AI Act") == "news"
    assert guess_mode("what is a vector database") == "explain"
    assert guess_mode("impact of remote work on productivity") == "general"
    assert strip_urls("Attention paper https://arxiv.org/abs/1706.03762 please") == "Attention paper please"


def test_options_are_normalised():
    o = ResearchOptions.build(mode="bogus", depth="huge", time_range="decade",
                              include_domains="https://www.Nature.com/articles, arxiv.org ,", exclude_domains=["", "x.com"])
    assert (o.mode, o.depth, o.time_range) == ("auto", "standard", "any")
    assert o.include_domains == ["nature.com", "arxiv.org"] and o.exclude_domains == ["x.com"]


# ---------------------------------------------------------------------------
# Search provider chain
# ---------------------------------------------------------------------------

def test_search_falls_back_through_providers_and_caches(monkeypatch):
    calls = []

    def broken(req):
        calls.append("broken")
        raise RuntimeError("rate limited")

    def empty(req):
        calls.append("empty")
        return []

    def good(req):
        calls.append("good")
        return [SearchResult("A", "https://keep.org/a", "s"), SearchResult("B", "https://spam.com/b", "s")]

    monkeypatch.setattr(search_engine, "PROVIDERS", {
        "broken": (broken, lambda: True), "empty": (empty, lambda: True), "good": (good, lambda: True)})
    monkeypatch.setenv("WEB_SEARCH_PROVIDERS", "broken,empty,good")
    search_engine.clear_cache()
    breaker.reset()

    req = SearchRequest("unique query 1", exclude_domains=["spam.com"])
    out = search_engine.search(req)
    assert out.provider == "good" and [r.url for r in out.results] == ["https://keep.org/a"]
    assert calls == ["broken", "empty", "good"]

    search_engine.search(req)                       # cached: no provider called
    assert calls == ["broken", "empty", "good"]

    search_engine.search(SearchRequest("unique query 2"))  # "broken" fails twice → circuit opens
    search_engine.search(SearchRequest("unique query 3"))
    assert calls.count("broken") == 2
    breaker.reset()
    search_engine.clear_cache()


def test_domain_filters_become_site_operators():
    req = SearchRequest("rag eval", include_domains=["arxiv.org", "acl.org"], exclude_domains=["medium.com"])
    assert search_engine._with_site_operators(req) == "rag eval (site:arxiv.org OR site:acl.org) -site:medium.com"


# ---------------------------------------------------------------------------
# Page fetching / extraction
# ---------------------------------------------------------------------------

def test_private_addresses_are_never_fetched():
    for url in ("http://127.0.0.1:8000/admin", "http://169.254.169.254/latest/meta-data", "file:///etc/passwd"):
        page = fetch_page(url)
        assert not page.ok and page.error


def test_pdf_text_and_title_are_extracted():
    import fitz
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Permission to copy is granted for scholarly use.")
    page.insert_text((72, 100), "Sparse Mixture Routing For Language Models")
    page.insert_text((72, 140), "We study routing in mixture of experts and report results.")
    data = doc.tobytes()
    out = _extract_pdf(data)
    assert out.kind == "pdf"
    assert out.title == "Sparse Mixture Routing For Language Models"
    assert "routing in mixture of experts" in out.text


def test_html_extraction_skips_navigation():
    body = " ".join(f"Real article sentence number {i} about solar panels." for i in range(60))
    html = (f"<html><head><title>Solar</title></head><body><nav>Home About Login</nav>"
            f"<article><h1>Solar panels</h1><p>{body}</p></article><footer>Cookie policy</footer></body></html>")
    out = _extract_html(html, "https://news.example.org/solar")
    assert "Real article sentence number 5" in out.text
    assert "Cookie policy" not in out.text and "Home About Login" not in out.text


# ---------------------------------------------------------------------------
# Choosing pages to read (the old agent read only the first query's hits)
# ---------------------------------------------------------------------------

def test_reading_round_robins_across_queries_and_caps_sites():
    state = initial_state("q")
    state["iteration"] = 1
    hits = []
    for qi, q in enumerate(["alpha", "beta", "gamma"]):
        for rank in range(4):
            url = f"https://bigsite.com/{q}{rank}" if rank < 3 and q == "alpha" else f"https://{q}{rank}.org/x"
            hits.append(SearchResult(q, url, "s", query_idx=qi, round=1, rank=rank))
    hits.append(SearchResult("old", "https://old.org", "s", query_idx=0, round=0, rank=0))
    state["search_results"] = hits
    state["failed_urls"] = ["https://beta0.org/x"]

    picked = [r.url for r, _ in select_candidates(state, n=3)]
    # First pick of each angle before any second pick; failed and other-round hits skipped
    assert picked[:3] == ["https://bigsite.com/alpha0", "https://beta1.org/x", "https://gamma0.org/x"]
    assert "https://old.org" not in picked and "https://beta0.org/x" not in picked
    assert sum("bigsite.com" in u for u in picked) <= 2


def test_pasted_urls_are_read_first():
    state = initial_state("Explain https://arxiv.org/abs/1706.03762")
    state["iteration"] = 1
    state["seed_urls"] = ["https://arxiv.org/abs/1706.03762"]
    state["search_results"] = [SearchResult("x", "https://arxiv.org/pdf/1706.03762v5", "s", round=1),
                               SearchResult("y", "https://y.org", "s", round=1)]
    picked = select_candidates(state, n=2)
    assert picked[0] == (picked[0][0], True) and picked[0][0].url == "https://arxiv.org/abs/1706.03762"
    assert [r.url for r, _ in picked[1:]] == ["https://y.org"]   # the pdf duplicate of the seed is skipped


# ---------------------------------------------------------------------------
# The whole graph
# ---------------------------------------------------------------------------

def run_stream(query="Explain the transformer paper", **opts):
    from app.web_research_agent import stream_agent
    return list(stream_agent(query, ResearchOptions.build(**opts)))


def test_full_run_two_rounds_structured_report(fakes):
    events = run_stream(mode="auto", depth="standard")
    statuses = [e["status"] for e in events]
    nodes = [s for s in statuses if s not in ("progress", "report_delta")]
    assert nodes == ["start", "plan", "search", "read", "analyze", "search", "read", "analyze",
                     "write_report", "complete"]
    assert "report_delta" in statuses and "progress" in statuses

    final = events[-1]["data"]
    assert final["mode"] == "paper" and final["mode_label"] == "Paper study guide"
    sources = final["sources"]
    assert [s["id"] for s in sources] == [f"S{i}" for i in range(1, len(sources) + 1)]
    # Round 1 read pages from every planned angle, round 2 read the gap query's pages
    queries_read = {s["query"] for s in sources}
    assert {"alpha angle", "beta angle", "gamma angle", "gap query"} <= queries_read
    assert all("-1.example.com" not in s["url"] for s in sources)          # failed pages skipped, not cited

    report = final["report"]
    assert "[Source 2]" not in report and "[S99]" not in report and "made up link" not in report
    assert "[S1][S3]" in report and "[S2][S3]" in report
    assert "## Sources" in report and report.count("**[S") == len(sources)
    assert "## Further reading" in report
    assert final["suggested_questions"] == ["How is positional encoding done?"]
    assert final["analysis"]["key_points"][0]["sources"] == ["S1"]           # S99 doesn't exist → dropped
    assert len(final["evidence"]) == len(sources) and final["evidence"][0]["text"]
    assert final["stats"]["sources_read"] == len(sources) and final["error"] is None
    # The live draft adds up to the report body
    streamed = "".join(e["data"]["text"] for e in events if e["status"] == "report_delta")
    assert streamed.startswith("# Transformers — Study Guide")


def test_quick_depth_never_loops(fakes):
    fakes.sufficient_after = 99            # model keeps asking for more
    events = run_stream(depth="quick", mode="general")
    assert [e["status"] for e in events].count("search") == 1
    assert events[-1]["status"] == "complete"


def test_cancel_stops_the_run(fakes):
    from app.web_research_agent import stream_agent
    cancel = threading.Event()
    seen = []
    for e in stream_agent("q", ResearchOptions.build(depth="quick"), cancel):
        seen.append(e["status"])
        if e["status"] == "plan":
            cancel.set()
    assert "complete" not in seen and "write_report" not in seen


def test_report_survives_llm_failure(fakes, monkeypatch):
    def broken(prompt, cancel, **kw):
        raise RuntimeError("API key expired.\nmore detail")
    monkeypatch.setattr(agent_llm, "generate_text_cancellable", broken)
    final = run_stream(depth="quick")[-1]["data"]
    assert final["sources"]                                     # search + read still worked
    assert any("API key expired." in w and "more detail" not in w for w in final["warnings"])
    assert final["error"]                                       # nothing could be written


# ---------------------------------------------------------------------------
# Follow-up questions
# ---------------------------------------------------------------------------

def test_followup_answers_from_evidence_and_can_search_more(fakes, monkeypatch):
    from app.web_research_agent import followup as fu
    evidence = [{"id": f"S{i}", "url": f"https://s{i}.org", "title": f"S{i}", "site": f"s{i}.org",
                 "kind": "web", "text": f"text {i} about positional encoding"} for i in range(1, 7)]
    monkeypatch.setattr(fu, "search", lambda req: SearchOutcome(results=fake_results("new"), provider="fake"))
    monkeypatch.setattr(fu, "fetch_many", fake_fetch_many)

    out = fu.answer_followup("How are positions encoded?", evidence, research_query="transformers",
                             search_web=True)
    assert out["answer"] == "Positional encodings use sinusoids [S1] and newer work [S7], not ."
    assert [s["id"] for s in out["new_sources"]] == ["S7", "S8", "S9"]
    assert out["cited"] == ["S1", "S7"] and len(out["new_evidence"]) == 3


# ---------------------------------------------------------------------------
# HTTP API
# ---------------------------------------------------------------------------

def sse_events(text: str):
    return [json.loads(line[6:]) for line in text.splitlines() if line.startswith("data: ")]


def test_stream_endpoint_saves_session_and_followup_reloads_it(fakes, alice):
    import uuid
    sid = str(uuid.uuid4())
    r = alice.get("/api/py/web-research/stream", params={
        "query": "Explain the transformer paper", "session_id": sid, "mode": "paper", "depth": "quick",
        "include_domains": "arxiv.org", "time_range": "year"})
    assert r.status_code == 200
    events = sse_events(r.text)
    final = events[-1]
    assert final["status"] == "complete" and "evidence" not in final["data"]   # bulky text stays server-side
    assert final["data"]["options"]["include_domains"] == ["arxiv.org"]

    saved = alice.get(f"/api/py/conversations/{sid}").json()["messages"]
    assert saved[0]["content"] == "Explain the transformer paper"
    assert json.loads(saved[1]["content"])["evidence"]

    # Follow-up by session (as after a page reload): evidence comes from the database
    r = alice.post("/api/py/web-research/followup", json={"question": "What about positions?", "session_id": sid})
    assert r.status_code == 200, r.text
    assert "[S1]" in r.json()["answer"] and "new_evidence" not in r.json()
    msgs = alice.get(f"/api/py/conversations/{sid}").json()["messages"]
    assert len(msgs) == 4 and json.loads(msgs[3]["content"])["type"] == "followup"

    # Follow-up by run id (same browser session)
    r = alice.post("/api/py/web-research/followup", json={"question": "Again?", "run_id": final["data"]["run_id"]})
    assert r.status_code == 200


def test_followup_for_unknown_run_is_404(alice, bob):
    assert alice.post("/api/py/web-research/followup", json={"question": "x", "run_id": "nope"}).status_code == 404
    assert alice.post("/api/py/web-research/followup", json={"question": "x", "session_id": "nope"}).status_code == 404


def test_stream_rejects_oversized_query(alice):
    assert alice.get("/api/py/web-research/stream", params={"query": "x" * 2001}).status_code == 422


def test_capabilities_lists_modes_and_providers(alice):
    body = alice.get("/api/py/web-research/capabilities").json()
    assert [m["id"] for m in body["modes"]] == ["general", "paper", "compare", "news", "explain"]
    assert body["depths"] == ["quick", "standard", "deep"]
    assert isinstance(body["providers"], list)
