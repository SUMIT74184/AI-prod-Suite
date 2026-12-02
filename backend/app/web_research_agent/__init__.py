# ---------------------------------------------------------------------------
# web_research_agent package
#
# A LangGraph research agent:  plan → search → read → analyze ⟲ → write_report
#
# Structure:
#   nodes/       — graph nodes (plan, search, read, analyze, write_report)
#   tools/       — search provider chain, scholarly indexes, page/PDF fetching, passage ranking
#   streaming/   — SSE event formatting
#   modes.py     — research modes (general, paper study guide, compare, news brief, explainer)
#   evidence.py  — source numbering, LLM context, citation checks
#   followup.py  — answering follow-up questions from the saved evidence
#   state.py     — AgentState, SearchResult, Source, ResearchOptions
#   config.py    — depth profiles and limits
#   runner.py    — public API
#
# Public API:
#   run_agent(query, options)              → result payload (blocking)
#   stream_agent(query, options, cancel)   → generator of SSE events
#   answer_followup(question, evidence, …) → answer dict

from app.web_research_agent.followup import answer_followup
from app.web_research_agent.runner import run_agent, stream_agent
from app.web_research_agent.state import ResearchOptions

__all__ = ["answer_followup", "run_agent", "stream_agent", "ResearchOptions"]
