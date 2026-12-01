"""
config.py
=========
Centralized configuration for the AI Productivity Suite backend.

Reads from environment variables (loaded from .env in the backend root).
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
OPENROUTER_MODEL = os.getenv("OPENROUTER_MODEL", "google/gemini-2.0-flash-exp:free")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()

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
