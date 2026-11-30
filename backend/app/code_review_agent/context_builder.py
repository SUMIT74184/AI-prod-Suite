"""
code_review_agent/context_builder.py
======================================
Analyzes the git diff and determines if additional repository context 
is required (e.g., full file contents, symbol definitions).
If context is needed, it issues ToolCalls to the CLI.
"""

import json
import logging
from app.core.llm_client import generate_text
from app.code_review_agent.state import ReviewState
from app.code_review_agent.tools import request_read_file
from app.code_review_agent.json_parsing import extract_object
from langgraph.types import interrupt
from app.services.git_fetcher import MAX_FILE_BYTES, MAX_TOTAL_BYTES

logger = logging.getLogger(__name__)

def context_builder_node(state: ReviewState) -> dict:
    """
    Looks at the diff and decided if we have enough context.
    If we need more context, we issue tool calls.
    """
    logger.info("[context_builder] Checking context for diff...")

    # Only the CLI can run tools and resume. Elsewhere, halting would end the review
    # with no findings, so skip the LLM call entirely.
    if not state.get("allow_tool_calls"):
        return {"status": "context_built"}

    # If this is the first time running, we ask the LLM if we need to read full files
    prompt = f"""\
You are an expert code reviewer. You are reviewing a git diff.
To do a thorough job, do you need to see the full contents of any files mentioned in the diff?

Diff:
```
{state['git_diff'][:2000]} # Truncated for safety
```

If you have enough context to review just the diff, return {{"needs_files": []}}.
If you need to read the full contents of files, return a JSON object: {{"needs_files": ["path/to/file1.py", "path/to/file2.py"]}}.
Return ONLY valid JSON.
"""
    try:
        raw = generate_text(prompt, timeout=40) or ""
        parsed = extract_object(raw, lambda o: isinstance(o.get("needs_files"), list))
        needs_files = parsed.get("needs_files", [])
        
        pending = []
        import uuid
        from app.code_review_agent.state import ToolCall
        
        for filepath in needs_files:
            if filepath not in state.get("context_files", {}):
                pending.append(vars(ToolCall(
                    id=str(uuid.uuid4()),
                    tool_name="read_file",
                    arguments={"filepath": filepath}
                )))
        
        if pending:
            logger.info("[context_builder] Requesting %d files from CLI", len(pending))
            return {"pending_tool_calls": pending, "status": "waiting_for_tools"}
            
        return {"status": "context_built"}
        
    except Exception as e:
        logger.error("[context_builder] LLM parsing failed: %s", e)
        # On failure, proceed without extra context
        return {"status": "context_built"}


def await_tools_node(state: ReviewState) -> dict:
    """
    Pause the graph until the CLI has run the pending tool calls.

    interrupt() saves the state in the checkpointer and returns control to the
    caller. The CLI's results come back through Command(resume=...), keyed by
    tool call id, and the graph carries on from here.
    """
    pending = state.get("pending_tool_calls", [])
    logger.info("[await_tools] Waiting for the CLI to run %d tool call(s)", len(pending))
    results = interrupt({"tool_calls": pending})

    context_files = dict(state.get("context_files", {}))
    total = len(state.get("git_diff", "").encode("utf-8")) + sum(len(b.encode("utf-8")) for b in context_files.values())
    received = skipped = 0
    for call in pending:
        if call["id"] not in results:
            continue
        name = call["arguments"].get("filepath") or call["id"]
        body = str(results[call["id"]])
        size = len(body.encode("utf-8"))
        # Same limits as repo review: keep the prompt small enough to answer quickly
        if size > MAX_FILE_BYTES or total + size > MAX_TOTAL_BYTES:
            skipped += 1
            continue
        context_files[name] = body
        total += size
        received += 1
    logger.info("[await_tools] Added %d of %d file(s) to the prompt; skipped %d over the size limits",
                received, len(pending), skipped)
    return {"context_files": context_files, "pending_tool_calls": [], "status": "context_built"}
