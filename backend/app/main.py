"""
main.py
=======
AI Productivity Suite — FastAPI application entry point.

Creates the FastAPI app, mounts the routers and sets CORS.
Every route except /api/py/health, the GitHub webhook (verified by its
signature instead) and workflow webhooks (POST /api/py/workflow-hooks/{token},
where the long random token is the credential) needs a signed-in user (see
core/auth.py).

To run locally:
    docker compose up -d db          # from the repo root
    cd backend
    alembic upgrade head
    uvicorn app.main:app --reload --port 8000
"""

import logging
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from app.config import CORS_ORIGINS
from app.core.auth import AuthContext, audit, current_ctx, require_role
from app.core.database import delete_db_session, get_session, get_user_sessions, update_session_title

# ---------------------------------------------------------------------------
# Routers
# ---------------------------------------------------------------------------
from app.routers.chat import router as chat_router
from app.routers.ingest import router as ingest_router
from app.routers.generate import router as generate_router
from app.prompt_playground.api.router import router as prompt_playground_router
from app.routers.code_review import router as code_review_router
from app.routers.review_orchestrator import router as review_orchestrator_router
from app.routers.web_research import router as web_research_router
from app.routers.admin import router as admin_router
from app.routers.github import router as github_router
from app.routers.workspaces import router as workspaces_router
from app.routers.notifications import router as notifications_router
from app.routers.workflows import router as workflows_router
from app.routers.policy import router as policy_router
from app.routers.usage import router as usage_router
from app.routers.llm_settings import router as llm_settings_router
from app.routers.api_tokens import router as api_tokens_router
from app.core.llm_errors import LLMNotConfigured
from app.core.policy import guard

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# App setup
# ---------------------------------------------------------------------------

@asynccontextmanager
async def lifespan(_app):
    # GitHub App credentials created from the app (stored encrypted in the database)
    from app.github import app_setup
    try:
        app_setup.load(force=True)
    except Exception as exc:
        logger.error("Could not load GitHub App settings: %s", exc)
    # Pick up pull request reviews interrupted by a restart
    from app.github.reviewer import recover
    try:
        recover()
    except Exception as exc:
        logger.error("Could not recover pending PR reviews: %s", exc)
    # Workflow runs: run the worker in this process unless a separate one is deployed
    from app.config import WORKFLOW_WORKER
    from app.workflow_engine import worker as workflow_worker
    if WORKFLOW_WORKER == "inline":
        workflow_worker.start_inline()
    yield
    if WORKFLOW_WORKER == "inline":
        workflow_worker.stop_inline()


app = FastAPI(
    lifespan=lifespan,
    title="AI Productivity Suite Backend",
    description=(
        "FastAPI backend powering the Research Assistant (RAG pipeline), "
        "Code Reviewer, Web Research Agent, Prompt Library and Workflow engine."
    ),
    version="2.1.0",
)

# Only the frontend's own origins may call the API from a browser.
# Set CORS_ORIGINS (comma separated) for deployed domains.
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Workspace-Id", "Idempotency-Key", "Last-Event-ID"],
)

# The database schema is managed by Alembic: run `alembic upgrade head` before starting.

# ---------------------------------------------------------------------------
# Mount routers
# ---------------------------------------------------------------------------

# Each module's routers carry its parental-control guard (core/policy.py): an owner can
# turn the module off for non-owners and cap their AI requests per 24 hours.
_research = [Depends(guard("research-assistant", ai=r"^POST /api/py/(chat|generate/)"))]
_web = [Depends(guard("web-research-agent", ai=r"^(POST /api/py/web-research/(run|followup)|GET /api/py/web-research/stream)$"))]
_review = [Depends(guard("code-reviewer", ai=r"^POST /api/(py/code-review/(run|jobs|repo-jobs)|v1/review/cli)$"))]
_prompts = [Depends(guard("prompts", ai=r"^POST /api/py/prompt-playground/(execute|compare|stream)$"))]
_workflows = [Depends(guard("workflow-automation", skip=r"^/api/py/workflow-hooks/"))]

app.include_router(chat_router, dependencies=_research)                # Research Assistant chat (RAG)
app.include_router(ingest_router, dependencies=_research)              # Document ingestion (file / YouTube / URL)
app.include_router(generate_router, dependencies=_research)            # Summary / notes / flashcards / mind map
app.include_router(web_research_router, dependencies=_web)             # Web Research Agent
app.include_router(code_review_router, dependencies=_review)           # Code Review Agent (web)
app.include_router(prompt_playground_router, dependencies=_prompts)    # Prompt library
app.include_router(review_orchestrator_router, dependencies=_review)   # Code Review Agent (CLI protocol)
app.include_router(admin_router)                # Platform admin (admins only)
app.include_router(github_router)               # GitHub App: automatic PR reviews
app.include_router(workspaces_router)           # Team workspaces, members and invites
app.include_router(notifications_router)        # Slack / Discord / Teams / webhook notifications
app.include_router(workflows_router, dependencies=_workflows)  # Workflow engine: definitions, runs, live events
app.include_router(policy_router)                # Parental controls (workspace rules)
app.include_router(usage_router)                 # Usage and plan limits
app.include_router(llm_settings_router)          # Settings -> AI models (bring your own key)
app.include_router(api_tokens_router)            # Personal access tokens for the lumina CLI


@app.exception_handler(LLMNotConfigured)
async def llm_not_configured(_request: Request, exc: LLMNotConfigured) -> JSONResponse:
    """No model this workspace can use: say how to add one instead of a 500."""
    return JSONResponse(status_code=409, content={"detail": str(exc)})

# ---------------------------------------------------------------------------
# Health check (public)
# ---------------------------------------------------------------------------

@app.get("/api/py/health")
def health_check() -> dict:
    """Liveness probe. Returns 200 if the server is running."""
    return {"status": "healthy", "version": "2.1.0"}


@app.get("/api/py/health/llm")
def llm_info(ctx: AuthContext = Depends(current_ctx)) -> dict:
    """The active LLM provider and model (signed-in users only)."""
    from app.core.llm_client import get_active_provider, OPENROUTER_MODEL
    import os
    return {
        "provider": get_active_provider(),
        "openrouter_model": OPENROUTER_MODEL if os.environ.get("OPENROUTER_API_KEY") else None,
        "openrouter_configured": bool(os.environ.get("OPENROUTER_API_KEY", "").strip()),
        "gemini_configured": bool(os.environ.get("GEMINI_API_KEY", "").strip()),
    }


# ---------------------------------------------------------------------------
# The signed-in user
# ---------------------------------------------------------------------------

@app.get("/api/py/me")
def me(ctx: AuthContext = Depends(current_ctx)) -> dict:
    """Who the backend thinks you are, and your current workspace and role."""
    return {
        "user_id": ctx.user_id, "email": ctx.email, "name": ctx.name,
        "workspace_id": ctx.workspace_id, "role": ctx.role, "is_admin": ctx.is_admin,
    }


# ---------------------------------------------------------------------------
# Conversation history (scoped to the caller's workspace)
# ---------------------------------------------------------------------------

@app.get("/api/py/conversations")
def list_conversations(module: Optional[str] = None, ctx: AuthContext = Depends(require_role("viewer"))):
    """List the workspace's conversations, optionally filtered by module."""
    return get_user_sessions(ctx, module)


@app.get("/api/py/conversations/{session_id}")
def get_conversation(session_id: str, ctx: AuthContext = Depends(require_role("viewer"))):
    """Full message history for one conversation."""
    data = get_session(ctx, session_id)
    if not data:
        raise HTTPException(status_code=404, detail="Session not found")
    return data


class UpdateSessionRequest(BaseModel):
    title: str


@app.patch("/api/py/conversations/{session_id}")
def update_conversation(session_id: str, req: UpdateSessionRequest,
                        ctx: AuthContext = Depends(require_role("editor"))):
    """Rename a conversation."""
    if not req.title.strip():
        raise HTTPException(status_code=400, detail="Title can't be empty")
    if not update_session_title(ctx, session_id, req.title.strip()):
        raise HTTPException(status_code=404, detail="Session not found")
    return {"status": "success", "session_id": session_id, "new_title": req.title.strip()}


@app.delete("/api/py/conversations/{session_id}")
def delete_conversation(session_id: str, ctx: AuthContext = Depends(require_role("editor"))):
    """Delete a conversation and its documents."""
    if not get_session(ctx, session_id):
        raise HTTPException(status_code=404, detail="Session not found")
    from app.rag.store import delete_session
    delete_session(session_id)
    delete_db_session(ctx, session_id)
    audit(ctx, "conversation.delete", "conversation", session_id)
    return {"status": "deleted", "session_id": session_id}
