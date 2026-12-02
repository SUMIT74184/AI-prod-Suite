"""
web_research_agent/graph.py
============================
The LangGraph StateGraph of the Web Research Agent.

    START
      │
      ▼
    [plan]          — choose mode, title, search queries; pick up pasted URLs
      │
      ▼
    [search]  ◄─────────────────────────┐   web/news + scholarly indexes, in parallel
      │                                 │
      ▼                                 │ needs_more (gap-filling queries;
    [read]                              │  up to the depth's max_rounds)
      │                                 │
      ▼                                 │
    [analyze] ── need_more ─────────────┘
      │ sufficient
      ▼
    [write_report] ──► END                  structured report in the mode's layout

Nodes take (state, config); config["configurable"]["cancel"] is a threading.Event
that stops the run when the client goes away.
"""

import logging

from langgraph.graph import END, StateGraph

from app.web_research_agent.nodes import analyze_node, plan_node, read_node, search_node, write_report_node
from app.web_research_agent.state import AgentState

logger = logging.getLogger(__name__)


def route_after_analyze(state: AgentState) -> str:
    if state.get("needs_more", False):
        logger.info("Routing: analyze → search (round %d)", state["iteration"] + 1)
        return "search"
    return "write_report"


def build_graph() -> StateGraph:
    workflow = StateGraph(AgentState)
    workflow.add_node("plan", plan_node)
    workflow.add_node("search", search_node)
    workflow.add_node("read", read_node)
    workflow.add_node("analyze", analyze_node)
    workflow.add_node("write_report", write_report_node)

    workflow.set_entry_point("plan")
    workflow.add_edge("plan", "search")
    workflow.add_edge("search", "read")
    workflow.add_edge("read", "analyze")
    workflow.add_conditional_edges("analyze", route_after_analyze,
                                   {"search": "search", "write_report": "write_report"})
    workflow.add_edge("write_report", END)
    return workflow


compiled_graph = build_graph().compile()
logger.info("Web Research Agent graph compiled successfully.")
