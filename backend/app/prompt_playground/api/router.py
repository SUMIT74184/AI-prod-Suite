"""
Prompt Playground Router
------------------------
FastAPI endpoints for prompt management, multi-model execution, comparison, versioning, and history.
"""

import uuid
from typing import List, Optional, Dict, Any
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from app.prompt_playground.schemas.prompt_schema import PromptCreate, PromptResponse, PromptUpdate
from app.prompt_playground.schemas.execution_schema import ExecuteRequest, ExecuteResponse, CompareRequest, CompareResponse
from app.prompt_playground.repositories.prompt_repository import PromptRepository
from app.prompt_playground.services.execution_service import ExecutionService
from app.core.auth import AuthContext, require_role

router = APIRouter(prefix="/api/py/prompt-playground", tags=["Prompt Playground"])

# Initial seed data for pre-built templates
SEED_PROMPTS = [
    {
        "name": "Customer Support Email",
        "section": "My Prompts",
        "description": "Polite customer support email response generator",
        "tags": ["Email", "Support"],
        "system_prompt": "You are a helpful customer support agent for Acme Corp. Always be polite, empathetic, and concise.",
        "user_prompt": "Draft an email responding to a customer named {{customer_name}} about their delayed order of {{product}}. The new ETA is {{eta}}.",
        "provider": "OpenAI",
        "model": "GPT-4o"
    },
    {
        "name": "Code Reviewer Agent",
        "section": "Team Prompts",
        "description": "Senior software engineer reviewing code snippets",
        "tags": ["Coding", "Security"],
        "system_prompt": "You are an expert senior software engineer. Review the provided code for bugs, security risks, performance, and formatting.",
        "user_prompt": "Review the following {{language}} code:\n\n{{code}}",
        "provider": "Anthropic",
        "model": "Claude 3.5 Sonnet"
    },
    {
        "name": "Meeting Summarizer",
        "section": "Templates",
        "description": "Extract action items and key decisions from transcripts",
        "tags": ["Summarization", "Productivity"],
        "system_prompt": "Extract action items, key decisions, and a concise summary from the meeting transcript.",
        "user_prompt": "Meeting Transcript:\n{{transcript}}",
        "provider": "Gemini",
        "model": "Gemini 1.5 Pro"
    }
]
# made changes like str basis and list added on the tags
def seed_db_if_empty(ctx: AuthContext):
    existing = PromptRepository.get_all_prompts(ctx)
    if not existing and ctx.has_role("editor"):
        for seed in SEED_PROMPTS:
            PromptRepository.create_prompt(
                ctx,
                name=str(seed["name"]),
                description=str(seed["description"]),
                section=str(seed["section"]),
                tags=list(seed["tags"]),
                system_prompt=str(seed["system_prompt"]),
                user_prompt=str(seed["user_prompt"]),
                provider=str(seed["provider"]),
                model=str(seed["model"])
            )

@router.get("/prompts")
def list_prompts(ctx: AuthContext = Depends(require_role("viewer"))) -> List[Dict[str, Any]]:
    """List all prompts from DB (with auto-seeding if empty)."""
    seed_db_if_empty(ctx)
    return PromptRepository.get_all_prompts(ctx)

@router.post("/prompts")
def create_prompt(payload: PromptCreate, ctx: AuthContext = Depends(require_role("editor"))) -> Dict[str, Any]:
    """Create a new prompt with initial version snapshot."""
    return PromptRepository.create_prompt(
        ctx,
        name=payload.name,
        description=payload.description or "",
        section=payload.section or "My Prompts",
        tags=payload.tags or [],
        system_prompt=payload.system_prompt or "",
        user_prompt=payload.user_prompt,
        provider=payload.default_provider or "OpenAI",
        model=payload.default_model or "GPT-4o"
    )

@router.get("/prompts/{prompt_id}")
def get_prompt(prompt_id: str, ctx: AuthContext = Depends(require_role("viewer"))) -> Dict[str, Any]:
    """Retrieve full prompt details including all historical versions."""
    prompt = PromptRepository.get_prompt_by_id(ctx, prompt_id)
    if not prompt:
        raise HTTPException(status_code=404, detail="Prompt not found")
    return prompt

@router.post("/prompts/{prompt_id}/versions")
def add_version(prompt_id: str, payload: Dict[str, Any], ctx: AuthContext = Depends(require_role("editor"))) -> Optional[Dict[str, Any]]:
    """Create a new version for an existing prompt."""
    try:
        return PromptRepository.add_version(
            ctx,
            prompt_id=prompt_id,
            system_prompt=payload.get("system_prompt", ""),
            user_prompt=payload.get("user_prompt", ""),
            provider=payload.get("provider", "OpenAI"),
            model=payload.get("model", "GPT-4o")
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))

@router.delete("/prompts/{prompt_id}")
def delete_prompt(prompt_id: str, ctx: AuthContext = Depends(require_role("editor"))) -> Dict[str, Any]:
    """Delete a prompt and all associated versions and run history."""
    success = PromptRepository.delete_prompt(ctx, prompt_id)
    if not success:
        raise HTTPException(status_code=404, detail="Prompt not found")
    return {"status": "deleted", "prompt_id": prompt_id}

@router.patch("/prompts/{prompt_id}")
def update_prompt(prompt_id: str, payload: PromptUpdate, ctx: AuthContext = Depends(require_role("editor"))) -> Dict[str, Any]:
    """Partially update prompt metadata (name, description, section, tags, is_favorite)."""
    result = PromptRepository.update_prompt(
        ctx,
        prompt_id=prompt_id,
        name=payload.name,
        description=payload.description,
        section=payload.section,
        tags=payload.tags,
        is_favorite=payload.is_favorite,
    )
    if not result:
        raise HTTPException(status_code=404, detail="Prompt not found")
    return result

class LiveVersion(BaseModel):
    version: Optional[int] = Field(default=None, ge=1, description="None: follow the latest version")


@router.put("/prompts/{prompt_id}/live")
def set_live_version(prompt_id: str, payload: LiveVersion, ctx: AuthContext = Depends(require_role("editor"))) -> Dict[str, Any]:
    """Choose the version that workflow steps following "Live" use."""
    try:
        result = PromptRepository.set_live_version(ctx, prompt_id, payload.version)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    if not result:
        raise HTTPException(status_code=404, detail="Prompt not found")
    return result


@router.get("/prompts/{prompt_id}/usage")
def get_usage(prompt_id: str, ctx: AuthContext = Depends(require_role("viewer"))) -> List[Dict[str, Any]]:
    """Workflows with a step that uses this prompt, so an editor knows what a change affects."""
    return PromptRepository.get_usage(ctx, prompt_id)


@router.post("/execute", response_model=ExecuteResponse)
async def execute_prompt(request: ExecuteRequest, ctx: AuthContext = Depends(require_role("editor"))) -> ExecuteResponse:
    """Execute a prompt completion against a single LLM provider model."""
    return await ExecutionService.execute_prompt(ctx, request)

@router.post("/compare", response_model=CompareResponse)
async def compare_models(request: CompareRequest, ctx: AuthContext = Depends(require_role("editor"))) -> CompareResponse:
    """Run a prompt concurrently against multiple LLM models and return comparative results."""
    return await ExecutionService.compare_models(ctx, request)

@router.post("/stream")
async def stream_prompt(request: ExecuteRequest, ctx: AuthContext = Depends(require_role("editor"))):
    """Stream a prompt completion via SSE (Server-Sent Events)."""
    return StreamingResponse(
        ExecutionService.stream_prompt(ctx, request),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive"}
    )

@router.get("/history")
def get_history(prompt_id: Optional[str] = None, limit: int = 20, ctx: AuthContext = Depends(require_role("viewer"))) -> List[Dict[str, Any]]:
    """Retrieve execution history logs."""
    try:
        if prompt_id:
            uuid.UUID(prompt_id)
    except ValueError:
        return []
    return PromptRepository.get_runs(ctx, prompt_id=prompt_id, limit=limit)
