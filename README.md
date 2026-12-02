<div align="center">

# AI Productivity Suite

**Research, review, automate. One workspace-scoped platform for AI-powered work.**

![Next.js](https://img.shields.io/badge/Next.js-16-000000?logo=nextdotjs&logoColor=white)
![React](https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=black)
![TypeScript](https://img.shields.io/badge/TypeScript-5-3178C6?logo=typescript&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![LangGraph](https://img.shields.io/badge/LangGraph-1C3C3C?logo=langchain&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)
![Clerk](https://img.shields.io/badge/Auth-Clerk-6C47FF?logo=clerk&logoColor=white)

[Modules](#modules) · [Architecture](#architecture) · [Quick start](#quick-start) · [Configuration](#configuration) · [Guides](#guides) · [Testing](#testing)

</div>

---

A Next.js frontend talks to a FastAPI backend that runs LangGraph agents, a RAG pipeline and a server-side workflow engine. All data is scoped to a workspace.

## Contents

- [Modules](#modules)
- [Architecture](#architecture)
- [Tech stack](#tech-stack)
- [Repository layout](#repository-layout)
- [Quick start](#quick-start)
- [Configuration](#configuration)
- [Guides](#guides)
  - [Clerk authentication](#clerk-authentication)
  - [AI models and bring-your-own-key](#ai-models-and-bring-your-own-key)
  - [Team workspaces](#team-workspaces)
  - [Slack and Discord notifications](#slack-and-discord-notifications)
  - [GitHub App for pull request reviews](#github-app-for-pull-request-reviews)
  - [`lumina` CLI](#lumina-cli)
  - [Importing legacy SQLite history](#importing-legacy-sqlite-history)
- [Workflow engine status](#workflow-engine-status)
- [Testing](#testing)
- [Design system](#design-system)

## Modules

| Module | Description |
|--------|-------------|
| 📚 **Research Assistant** | RAG over PDFs, Word documents, YouTube transcripts and web URLs. Chat with the sources and generate summaries, flashcards, quizzes and mind maps. |
| 🔍 **Code Reviewer** | Multi-agent code review on LangGraph with streamed progress. Available in the UI, as the `lumina` CLI, and as a GitHub App that reviews pull requests. |
| 🌐 **Web Research Agent** | Autonomous LangGraph agent that plans, searches, reads pages and writes a cited markdown report, streaming progress as it works. |
| ⚙️ **Workflow Automation** | Visual builder (React Flow) backed by a server-side engine. Triggers: manual, document upload, webhook, schedule. Steps: AI, conditions, transforms, HTTP, email, workspace tables, PDF/result output. |
| 🧩 **Prompt Library** | Versioned prompts with `{{variables}}`, test runs across models, and latency, token and cost metrics. |

Authentication, workspaces, usage tracking and model selection are shared by all modules.

## Architecture

```mermaid
graph TD
    subgraph Frontend [Next.js frontend]
        UI[React UI]
        Proxy[API proxy /api/py]
    end

    CLI[lumina CLI]

    subgraph Backend [FastAPI backend]
        API[Routers]
        RAG[RAG pipeline]
        Agents[LangGraph agents]
        WF[Workflow engine]
        Gen[Content generators]
    end

    subgraph External [External services]
        LLM[LLM providers]
        Clerk[Clerk]
        GH[GitHub]
    end

    subgraph Storage
        PG[(PostgreSQL)]
        Chroma[(ChromaDB)]
    end

    UI --> Proxy --> API
    CLI -->|API token| API
    UI --> Clerk
    API -->|verify session JWT| Clerk
    API --> RAG --> Chroma
    API --> Agents --> LLM
    API --> Gen --> LLM
    API --> WF --> LLM
    GH -->|webhooks| API
    API --> PG
    WF --> PG
```

Key design points:

- **Tenancy.** Every row belongs to a workspace. The client sends the active workspace in the `X-Workspace-Id` header and the backend checks membership and role on each request.
- **Authentication.** The backend verifies Clerk session tokens against Clerk's public keys. The CLI authenticates with workspace API tokens instead.
- **Workflow execution.** Runs execute on the server, not in the browser. State is persisted in PostgreSQL, so runs survive restarts. Workers claim queued runs with `FOR UPDATE SKIP LOCKED`.
- **Secrets.** Provider API keys, workflow secrets and notification webhooks are encrypted at rest with `SECRETS_ENCRYPTION_KEY` and never returned by the API.

## Tech stack

| Layer | Technologies |
|-------|--------------|
| Frontend | Next.js 16 (App Router), React 19, TypeScript, Tailwind CSS 4, shadcn/ui, Base UI, React Flow |
| Backend | Python 3, FastAPI, Uvicorn, Pydantic, SQLAlchemy, Alembic |
| AI | LangGraph, LangChain, Google GenAI SDK |
| Data | PostgreSQL 16, ChromaDB (vector store) |
| Auth | Clerk |
| LLM providers | Included models via OpenRouter or Gemini; per-workspace keys for Anthropic, OpenAI, Gemini, Mistral, DeepSeek, OpenRouter, Groq, xAI, Together and OpenAI-compatible endpoints |

## Repository layout

```text
.
├── backend/
│   ├── app/
│   │   ├── core/                 Config, auth, LLM clients, DB, API tokens
│   │   ├── routers/              HTTP endpoints
│   │   ├── code_review_agent/    Code review agents (LangGraph)
│   │   ├── web_research_agent/   Web research agent (LangGraph)
│   │   ├── workflow_engine/      Workflow executor, queue, worker
│   │   ├── rag/                  Embedders, retrievers, Chroma store
│   │   ├── generators/           Flashcards, quizzes, mind maps
│   │   ├── github/               GitHub App integration
│   │   ├── notifications/        Slack and Discord delivery
│   │   └── prompt_playground/    Prompt Library backend
│   ├── migrations/               Alembic migrations
│   ├── scripts/                  Maintenance scripts
│   └── tests/
├── frontend/
│   ├── app/                      App Router pages and modules
│   ├── components/               UI and workflow components
│   ├── lib/                      Client utilities and workflow helpers
│   └── bin/                      `lumina` CLI
├── docker-compose.yml            Local PostgreSQL
└── DESIGN.md                     Design system
```

## Quick start

### Prerequisites

- Node.js 20+ and pnpm
- Python 3.11+
- Docker (for PostgreSQL)
- A [Clerk](https://dashboard.clerk.com) application
- An LLM key: `OPENROUTER_API_KEY` or `GEMINI_API_KEY`

### 1. Database

```bash
docker compose up -d db      # PostgreSQL 16 on localhost:5433
```

### 2. Backend

```bash
cd backend
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env         # then edit; see Configuration
alembic upgrade head
uvicorn app.main:app --reload --port 8000
```

API docs: <http://localhost:8000/docs>. Workflow runs execute inside the API process by default. To use separate workers, set `WORKFLOW_WORKER=off` and run `python -m app.workflow_engine.worker`.

### 3. Frontend

```bash
cd frontend
pnpm install
cp .env.example .env.local   # then add the Clerk keys
pnpm dev
```

Open <http://localhost:3000>, sign up, and you land in a personal workspace. `GET /api/py/me` returns your user id, workspace and role.

## Configuration

### Backend (`backend/.env`)

| Variable | Required | Description |
|----------|----------|-------------|
| `DATABASE_URL` | Yes | e.g. `postgresql+psycopg://prodsuite:prodsuite_dev@localhost:5433/prodsuite` |
| `CORS_ORIGINS` | Yes | Allowed frontend origins, e.g. `http://localhost:3000` |
| `CLERK_PUBLISHABLE_KEY` | Yes | Same value as the frontend. The token issuer is derived from it. |
| `CLERK_SECRET_KEY` | Yes | Same value as the frontend |
| `SECRETS_ENCRYPTION_KEY` | Yes for BYOK, notifications, GitHub App | Fernet key. Generate with `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`. For rotation, list `new,old`. |
| `OPENROUTER_API_KEY` / `GEMINI_API_KEY` | One of them | Key for the included models. Also used for document embeddings (Gemini). |
| `ADMIN_EMAILS` | No | Verified emails allowed to open `/admin` and create the GitHub App |
| `PLATFORM_LLM_ENABLED` | No | `false` stops offering included models; workspaces then need their own key |
| `LLM_ALLOW_PRIVATE_ENDPOINTS` | No | `true` allows custom endpoints on private networks (e.g. local Ollama) |
| `SITE_URL` | No | Public frontend URL, used for webhook forwarding and redirects |
| `WORKFLOW_WORKER` | No | `inline` (default) or `off` |
| `WORKFLOW_MAX_*`, `WORKFLOW_RUN_TIMEOUT_S`, `WORKFLOW_RETENTION_DAYS` | No | Workflow limits; see `.env.example` |
| `SMTP_*` | No | Outgoing mail for workflow email steps |

`.env.example` documents every variable.

### Frontend (`frontend/.env.local`)

| Variable | Description |
|----------|-------------|
| `NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY` | Clerk publishable key |
| `CLERK_SECRET_KEY` | Clerk secret key |

> [!WARNING]
> Without valid Clerk keys every API call returns `503` and pages fail with "Publishable key not valid".

## Guides

### Clerk authentication

1. In the Clerk dashboard, create an application and enable the sign-in methods you want.
2. Under **Configure → API keys**, copy the publishable (`pk_test_…`) and secret (`sk_test_…`) keys.
3. Add them to both env files as described in [Configuration](#configuration).

### AI models and bring-your-own-key

Each workspace configures models in **Settings → AI models**.

- **Included models** use the server's key.
- **Own keys:** an owner adds provider keys. The provider bills the key's account. A key is validated against the provider's model list before saving, and only its last four characters are shown afterwards.
- **Per-module models:** owners choose a default model and may override it for Research Assistant, Code Reviewer, Web Research and Workflows. GitHub PR reviews use the Code Reviewer model of the workspace the repository is linked to.
- **Fallback:** when enabled, a request whose key is rejected, out of credit, rate limited or whose provider is down is retried on the included models. Wrong model names and bad requests still fail.
- **Custom endpoints** must be public `https` URLs, re-validated on every call to prevent access to internal networks.
- **Embeddings** for document indexing use the workspace's Gemini key if present, otherwise the server's `GEMINI_API_KEY`.

> [!NOTE]
> Claude Pro/Max and ChatGPT subscriptions cannot be used; providers only allow API keys in third-party apps.

### Team workspaces

Every user starts with a personal workspace. To collaborate:

1. Sidebar workspace menu → **New team workspace** (you become owner).
2. **Settings → Members** → enter an email and role → **Invite**. No email is sent; notify the person yourself.
3. The invitee signs in with that address. Once Clerk has verified it, the invite appears in their workspace menu.

| Role | Permissions |
|------|-------------|
| owner | Everything, including members, models and notifications |
| editor | Run agents; create and edit content |
| reviewer, viewer | Read-only |

A workspace always keeps at least one owner. Invites expire after 14 days.

### Slack and Discord notifications

Requires `SECRETS_ENCRYPTION_KEY`. Owners configure this in **Settings → Notifications**:

- **Slack:** create a Slack app → *Incoming Webhooks* → add to a channel. URL starts with `https://hooks.slack.com/services/`.
- **Discord:** *Server Settings → Integrations → Webhooks → New Webhook*. URL starts with `https://discord.com/api/webhooks/`.

Select events, click **Connect**, then **Send test message**. Notifications are sent when a GitHub PR review is posted and when a web research report completes. Only Slack and Discord URLs are accepted, the API never returns the stored URL, and user-supplied text cannot trigger mentions.

### GitHub App for pull request reviews

The app is created from within the product.

1. Set `SECRETS_ENCRYPTION_KEY` (the app's private key is stored encrypted).
2. Add your verified email to `ADMIN_EMAILS` and restart the backend.
3. Open **Code Reviewer → Connect GitHub** and fill in the form: unique app name, owner (account or organization), and webhook URL (`https://<domain>/api/py/github/webhook`; locally, use **Create a smee.io channel**).
4. Click **Create GitHub App** and confirm on GitHub.
5. Click **Connect repositories → Install on GitHub** and choose repositories. The installation is linked to the current workspace.

**Local webhook forwarding** (GitHub cannot reach `localhost`):

```bash
npx smee-client --url https://smee.io/YOUR_CHANNEL --target http://localhost:8000/api/py/github/webhook
```

<details>
<summary><b>Environment-based configuration</b></summary>

 For deployments where configuration must live in the environment, register the app manually at <https://github.com/settings/apps/new> with permissions *Pull requests: Read and write*, *Contents: Read-only*, *Metadata: Read-only*, event *Pull request*, *Request user authorization (OAuth) during installation* enabled, and callback URL `<site>/modules/code-reviewer/github`. Then set:

```
GITHUB_APP_ID=
GITHUB_APP_SLUG=
GITHUB_APP_PRIVATE_KEY_PATH=
GITHUB_WEBHOOK_SECRET=
GITHUB_CLIENT_ID=
GITHUB_CLIENT_SECRET=
GITHUB_MAX_REVIEWS_PER_HOUR=30
```

When `GITHUB_APP_ID` is set, these variables take precedence and in-app setup is disabled.

</details>

**Review behavior**

- Triggered on open, reopen, ready-for-review and new pushes. One review per commit; a newer push supersedes an in-progress review, and closing the PR cancels it.
- Drafts are skipped. Fork PRs are reviewed only when the author is an owner, member or collaborator.
- The bot posts one review: a summary with health score and all findings, plus inline comments on critical and high findings whose line is in the diff. Fixes that quote the changed code include a one-click `suggestion` block.

**Security**

- Webhooks require a valid `X-Hub-Signature-256`.
- `installation_id` from redirect URLs is never trusted. Linking exchanges the OAuth code and only links installations the user can access, within 15 minutes of clicking Connect.
- An installation linked to one workspace is never moved to another.
- The user token is not stored; installation tokens are held in memory for under an hour.

### `lumina` CLI

Terminal interface to the Code Reviewer.

> [!IMPORTANT]
> Requires migration `0009` (`alembic upgrade head`).

```bash
cd frontend && pnpm install && npm link
lumina login        # paste a token from Settings → Access tokens
                    # add --server <url> if the API is not on localhost:8000
lumina doctor       # verify setup
```

```bash
lumina diff                          # review uncommitted changes
lumina review src/                   # review files or folders
lumina fix                           # apply suggested fixes interactively
lumina diff --staged --fail-on high  # pre-commit gate
lumina review app.py --local         # offline, using GEMINI_API_KEY or OPENROUTER_API_KEY
```

Run `lumina --help` for all commands.

### Importing legacy SQLite history

Only needed to migrate data from the old SQLite `backend/data/chat_history.db`. Sign in once, then:

```bash
cd backend
python -m scripts.import_sqlite --owner user_XXXX --dry-run
python -m scripts.import_sqlite --owner user_XXXX
```

`user_XXXX` is your id from `/api/py/me`. The import is idempotent.

## Workflow engine status

> [!NOTE]
> Based on a source review (2026-12-02), not a new end-to-end test run.

### ✅ Implemented
- Workspace-isolated drafts and immutable published versions; graph validation; DAG execution with parallel branches
- Live step events (SSE), retries, timeouts, cancellation, retry-from-failed-step, run-from-step
- Leases and crash recovery; PostgreSQL multi-worker queue (`FOR UPDATE SKIP LOCKED`)
- Encrypted secrets (`{{secrets.NAME}}`), webhook and cron triggers, conditions
- AI, HTTP, email, data-table and PDF/output blocks

### 🚧 Pending
- For-each loops with concurrency limits
- Human approval steps
- Sub-workflows and code-review / web-research agent blocks
- Sandboxed script blocks
- Template gallery

### ⚠️ Not yet verified
- Browser walkthroughs and real SMTP delivery. Existing tests cover execution, recovery, triggers, secrets, output storage, graph conversion and SSE reconnects, but do not prove production integrations work.

### Deployment limitations
- Local output/PDF storage needs a shared volume when running multiple API servers.
- Webhook rate limiting is per API process.
- Public webhook forwarding depends on `SITE_URL` and the frontend proxy.
- Secrets shorter than four characters are not masked in logs.

Code: `backend/app/workflow_engine/`, `backend/app/routers/workflows.py`, `frontend/lib/workflows/`, `frontend/components/workflow/`, `frontend/app/modules/workflow-automation/`.

## Testing

```bash
# once: create the test database
PGPASSWORD=prodsuite_dev psql -h localhost -p 5433 -U prodsuite prodsuite -c "CREATE DATABASE prodsuite_test"

cd backend
DATABASE_URL=postgresql+psycopg://prodsuite:prodsuite_dev@localhost:5433/prodsuite_test alembic upgrade head
DATABASE_URL=postgresql+psycopg://prodsuite:prodsuite_dev@localhost:5433/prodsuite_test python -m pytest tests -q

cd ../frontend && pnpm test
```

Backend tests sign their own tokens and mock GitHub, so no Clerk or GitHub credentials are needed.

## Design system

<div align="center">

`#0a0a0a` canvas · white pill outlines · Inter + Geist Mono

</div>

Dark, minimal interface: near-black canvas (`#0a0a0a`), white pill outlines, Inter for text and Geist Mono for technical labels. See [`DESIGN.md`](DESIGN.md).
