"""
config.py
=========
Centralized configuration for the AI Productivity Suite backend.

Reads from environment variables, loaded from backend/.env. This is the only
env file the backend reads; modules import their settings from here instead of
loading env files themselves.
"""

import os
from pathlib import Path

from dotenv import load_dotenv

# ---------------------------------------------------------------------------
# Load .env from the backend root (one level above this file)
# ---------------------------------------------------------------------------
BACKEND_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(BACKEND_ROOT / ".env")

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
DATA_DIR = BACKEND_ROOT / "data"
DATA_DIR.mkdir(exist_ok=True)

# Postgres (see docker-compose.yml). The default matches the local dev container only.
DATABASE_URL = os.getenv(
    "DATABASE_URL", "postgresql+psycopg://prodsuite:prodsuite_dev@localhost:5433/prodsuite"
)
# Old SQLite file, only read by scripts/import_sqlite.py
DATABASE_PATH = os.getenv("DATABASE_PATH", str(DATA_DIR / "chat_history.db"))
CHROMA_DATA_DIR = str(DATA_DIR / "chroma_data")

# ---------------------------------------------------------------------------
# LLM Providers
# ---------------------------------------------------------------------------
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "").strip()
# The one default model for every module (chat, code review, research, workflows)
OPENROUTER_MODEL = os.getenv("OPENROUTER_MODEL", "").strip() or "nvidia/nemotron-3-ultra-550b-a55b:free"
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
# "Included models": the server's own keys above, offered to every workspace. Set to false to make
# every workspace bring its own API key (Settings -> AI models).
PLATFORM_LLM_ENABLED = os.getenv("PLATFORM_LLM_ENABLED", "true").strip().lower() not in ("0", "false", "no", "off")
# Let "Custom endpoint" keys point at private or local addresses (e.g. Ollama on localhost).
# Only for a server you alone use: anyone who can add a key could reach your internal network.
LLM_ALLOW_PRIVATE_ENDPOINTS = os.getenv("LLM_ALLOW_PRIVATE_ENDPOINTS", "false").strip().lower() in ("1", "true", "yes", "on")

# ---------------------------------------------------------------------------
# Code review of a repository URL
# ---------------------------------------------------------------------------
# Only https URLs on these hosts are cloned (comma separated). Anything else
# (file://, ssh, internal hosts) is refused before git runs.
REPO_REVIEW_HOSTS = {
    h.strip().lower()
    for h in os.getenv("REPO_REVIEW_HOSTS", "github.com,gitlab.com,bitbucket.org").split(",")
    if h.strip()
}

# ---------------------------------------------------------------------------
# Server
# ---------------------------------------------------------------------------
PORT = int(os.getenv("PORT", "8000"))
SITE_URL = os.getenv("SITE_URL", "http://localhost:3000")
SITE_NAME = os.getenv("SITE_NAME", "AI Productivity Suite")

# Browser origins allowed to call the API (comma separated)
CORS_ORIGINS = [o.strip() for o in os.getenv("CORS_ORIGINS", "http://localhost:3000").split(",") if o.strip()]

# ---------------------------------------------------------------------------
# Auth (Clerk)
# ---------------------------------------------------------------------------
# Same publishable key as the frontend; the token issuer is derived from it.
CLERK_PUBLISHABLE_KEY = os.getenv("CLERK_PUBLISHABLE_KEY", "").strip()
# Used to look up a new user's email and name. Never sent to the browser.
CLERK_SECRET_KEY = os.getenv("CLERK_SECRET_KEY", "").strip()
# Origins allowed in the token's azp claim (defaults to CORS_ORIGINS)
CLERK_AUTHORIZED_PARTIES = [
    o.strip() for o in os.getenv("CLERK_AUTHORIZED_PARTIES", ",".join(CORS_ORIGINS)).split(",") if o.strip()
]
# Verified emails that get platform admin access (comma separated)
ADMIN_EMAILS = {e.strip().lower() for e in os.getenv("ADMIN_EMAILS", "").split(",") if e.strip()}

# ---------------------------------------------------------------------------
# GitHub App (pull request reviews). See docs/github-app-setup.md.
# ---------------------------------------------------------------------------
GITHUB_APP_ID = os.getenv("GITHUB_APP_ID", "").strip()
GITHUB_APP_SLUG = os.getenv("GITHUB_APP_SLUG", "").strip()          # from https://github.com/apps/<slug>
GITHUB_APP_PRIVATE_KEY = os.getenv("GITHUB_APP_PRIVATE_KEY", "").strip().replace("\\n", "\n")
GITHUB_APP_PRIVATE_KEY_PATH = os.getenv("GITHUB_APP_PRIVATE_KEY_PATH", "").strip()
GITHUB_WEBHOOK_SECRET = os.getenv("GITHUB_WEBHOOK_SECRET", "").strip()
GITHUB_CLIENT_ID = os.getenv("GITHUB_CLIENT_ID", "").strip()
GITHUB_CLIENT_SECRET = os.getenv("GITHUB_CLIENT_SECRET", "").strip()
# Cost guard: at most this many PR reviews per workspace per hour
GITHUB_MAX_REVIEWS_PER_HOUR = int(os.getenv("GITHUB_MAX_REVIEWS_PER_HOUR", "30"))

# ---------------------------------------------------------------------------
# Secrets at rest (Slack / Discord webhook URLs)
# ---------------------------------------------------------------------------
# Fernet key(s), comma separated. The first encrypts; all of them decrypt, so a
# new key can be put first and the old one kept until secrets are re-saved.
# Generate one with:
#   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
SECRETS_ENCRYPTION_KEY = os.getenv("SECRETS_ENCRYPTION_KEY", "").strip()

# ---------------------------------------------------------------------------
# Workflow engine (see app/workflow_engine)
# ---------------------------------------------------------------------------
# "inline": the API process also runs the worker (development, single server).
# "off": the API only queues runs; start `python -m app.workflow_engine.worker` separately.
WORKFLOW_WORKER = os.getenv("WORKFLOW_WORKER", "inline").strip().lower()
WORKFLOW_FILES_DIR = Path(os.getenv("WORKFLOW_FILES_DIR", str(DATA_DIR / "workflow_files")))
# Per-workspace limits
WORKFLOW_MAX_ACTIVE_RUNS = int(os.getenv("WORKFLOW_MAX_ACTIVE_RUNS", "3"))       # queued + running
WORKFLOW_MAX_RUNS_PER_DAY = int(os.getenv("WORKFLOW_MAX_RUNS_PER_DAY", "500"))
# Per-run limits
WORKFLOW_RUN_TIMEOUT_S = int(os.getenv("WORKFLOW_RUN_TIMEOUT_S", str(15 * 60)))
WORKFLOW_MAX_LLM_CALLS_PER_RUN = int(os.getenv("WORKFLOW_MAX_LLM_CALLS_PER_RUN", "25"))
# Worker
WORKFLOW_WORKER_CONCURRENCY = int(os.getenv("WORKFLOW_WORKER_CONCURRENCY", "8"))    # runs at once per worker
WORKFLOW_RETENTION_DAYS = int(os.getenv("WORKFLOW_RETENTION_DAYS", "30"))

# ---------------------------------------------------------------------------
# Email for the workflow "Send email" step (SMTP: works with any provider)
# ---------------------------------------------------------------------------
SMTP_HOST = os.getenv("SMTP_HOST", "").strip()
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USERNAME = os.getenv("SMTP_USERNAME", "").strip()
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
SMTP_FROM = os.getenv("SMTP_FROM", "").strip()                      # e.g. "Workflows <bot@example.com>"
SMTP_SECURITY = os.getenv("SMTP_SECURITY", "starttls").strip().lower()   # starttls, ssl or none
WORKFLOW_MAX_EMAILS_PER_DAY = int(os.getenv("WORKFLOW_MAX_EMAILS_PER_DAY", "100"))   # recipients per workspace
