"""
code_review_agent/post_processor.py
===================================
Nodes for validating, deduplicating and scoring the findings from
combined_review. None of these nodes call the LLM.
"""

import logging
from app.code_review_agent.state import ReviewState

logger = logging.getLogger(__name__)

def validate_findings_node(state: ReviewState) -> dict:
    """Filters out hallucinations or low confidence findings."""
    logger.info("[validate_findings] Validating %d raw findings...", len(state.get("raw_findings", [])))
    
    validated = []
    for f in state.get("raw_findings", []):
        if f.get("confidence", 0.0) >= 0.7:
            validated.append(f)
            
    return {"validated_findings": validated, "status": "validated"}


def deduplicate_findings_node(state: ReviewState) -> dict:
    """Merges similar findings from different agents."""
    logger.info("[deduplicate_findings] Deduplicating findings...")
    
    # In a full implementation, we'd use an LLM to group similar findings by semantic meaning.
    # For now, we will do a simple grouping by line_ref and category.
    seen = set()
    dedup = []
    for f in state.get("validated_findings", []):
        key = f"{f.get('line_ref')}_{f.get('category')}"
        if key not in seen:
            seen.add(key)
            dedup.append(f)
            
    return {"deduplicated_findings": dedup, "status": "deduplicated"}


def aggregate_report_node(state: ReviewState) -> dict:
    """Calculates the health score and keeps fixes only for surviving high/critical findings.

    The summary, tips, fixes and tests already come from combined_review, so this node makes no LLM call.
    """
    logger.info("[aggregate_report] Aggregating report...")

    findings = state.get("deduplicated_findings", [])

    score = 100
    for f in findings:
        sev = f.get("severity", "medium").lower()
        if sev == "critical": score -= 20
        elif sev == "high": score -= 10
        elif sev == "medium": score -= 5
        elif sev == "low": score -= 2

    severe_ids = {f["id"] for f in findings if f.get("severity") in ("critical", "high")}
    fixes = [fx for fx in state.get("generated_fixes", []) if fx.get("finding_id") in severe_ids]

    return {"health_score": max(0, score), "generated_fixes": fixes, "status": "aggregated"}


def finalize_review_node(state: ReviewState) -> dict:
    logger.info("[finalize_review] Review complete.")
    return {"status": "complete"}
