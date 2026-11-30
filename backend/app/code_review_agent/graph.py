"""
code_review_agent/graph.py
============================
Builds and compiles the LangGraph StateGraph for the Production Code Review Agent.

Graph structure:
    START -> context_builder
    
    If context_builder needs files -> await_tools (interrupt; the CLI sends the
    files back and the graph resumes here) -> combined_review
    If context_builder is done -> combined_review

    combined_review (one LLM call: all 5 lenses + summary + fixes + tests)
    -> validate_findings -> deduplicate_findings -> aggregate_report -> finalize_review -> END
"""

import logging
from langgraph.graph import StateGraph, END
from langgraph.checkpoint.memory import InMemorySaver

from app.code_review_agent.state import ReviewState
from app.code_review_agent.context_builder import context_builder_node, await_tools_node
from app.code_review_agent.specialist_agents import combined_review_node
from app.code_review_agent.post_processor import (
    validate_findings_node,
    deduplicate_findings_node,
    aggregate_report_node,
    finalize_review_node
)

logger = logging.getLogger(__name__)

def should_continue_from_context_builder(state: ReviewState) -> str:
    """Conditional edge router from context builder."""
    if state.get("pending_tool_calls"):
        # await_tools pauses the graph until the CLI sends the files back
        return "await_tools"
    return "continue"

from typing import Any, cast

def build_graph() -> StateGraph:
    """Construct the StateGraph with all nodes and edges."""
    workflow = StateGraph(cast(Any, ReviewState))

    # 1. Context Builder
    workflow.add_node("context_builder", context_builder_node)
    workflow.add_node("await_tools", await_tools_node)
    
    # 2. All five specialist lenses in one LLM call
    workflow.add_node("combined_review", combined_review_node)
    
    # 3. Post-Processing
    workflow.add_node("validate_findings", validate_findings_node)
    workflow.add_node("deduplicate_findings", deduplicate_findings_node)
    workflow.add_node("aggregate_report", aggregate_report_node)
    workflow.add_node("finalize_review", finalize_review_node)

    # --- Edges ---
    workflow.set_entry_point("context_builder")

    workflow.add_conditional_edges(
        "context_builder",
        should_continue_from_context_builder,
        {
            "await_tools": "await_tools",
            "continue": "combined_review"
        }
    )

    workflow.add_edge("await_tools", "combined_review")
    workflow.add_edge("combined_review", "validate_findings")
    workflow.add_edge("validate_findings", "deduplicate_findings")
    workflow.add_edge("deduplicate_findings", "aggregate_report")
    workflow.add_edge("aggregate_report", "finalize_review")
    workflow.add_edge("finalize_review", END)

    return workflow

# Compile once.
# Web reviews never pause, so they run without a checkpointer (nothing kept in memory).
_workflow = build_graph()
compiled_graph = _workflow.compile()

# CLI reviews can pause for files, so their state is checkpointed per session
# (thread_id = session id). In memory: needs a single worker process, and a
# restart drops sessions that are waiting for files.
cli_checkpointer = InMemorySaver()
cli_graph = _workflow.compile(checkpointer=cli_checkpointer)

logger.info("Production Code Review Agent graph compiled successfully.")
