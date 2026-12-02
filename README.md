<div align="center">
  <h1>AI Productivity Suite</h1>
  <p><strong>A modern, high-performance AI productivity platform with 4 AI-powered modules and a shared prompt library. Built with a stunning xAI-inspired dark interface, featuring a Next.js frontend and a Python/FastAPI backend powered by LangGraph.</strong></p>
  <p>
    <a href="#features">Features</a> • 
    <a href="#tech-stack">Tech Stack</a> • 
    <a href="#architecture">Architecture</a> • 
    <a href="#project-structure">Project Structure</a> • 
    <a href="#getting-started">Getting Started</a> • 
    <a href="#design-system">Design System</a>
  </p>
</div>


cd backend && uvicorn app.main:app --reload --port 8000
---

## Features

The AI Productivity Suite is divided into 4 modules, designed to accelerate research, development, and workflow automation. Everything belongs to a workspace: you sign in with Clerk, and your conversations, documents, prompts and reviews are private to your workspace.

### 1. AI Research Assistant
RAG-powered document analysis engine. Ingest PDFs, Word documents, YouTube transcripts, and Web URLs to chat with your data. Features structured content generation including:
- Smart Summaries & Notes
- Auto-generated Flashcards & Quizzes
- Visual Mind Maps

### 2. AI Code Reviewer
Automated, multi-step code analysis powered by LangGraph.
- Deep bug detection and optimization suggestions.
- Real-time streaming of analysis steps.
- Comes with a global CLI tool (`ai-reviewer`) for terminal-based reviews.
- Reviews GitHub pull requests automatically through a GitHub App: a summary on every PR and inline comments with suggested fixes (see `docs/setup.md`).

### 3. Web Research Agent
An autonomous web research assistant driven by LangGraph.
- Automatically plans research, searches the web, reads pages, and synthesizes findings.
- Streams live progress and intermediate insights to the UI.
- Generates comprehensive markdown reports with citations.

### 4. Workflow Automation
A visual workflow builder backed by a workflow engine on the server.
- Build a pipeline on a React Flow canvas. Start it by hand, from an uploaded document, from a webhook URL or on a schedule. Add AI steps (extract skills, summarize, rewrite… or your own instructions), Yes/No conditions, data transforms and checks, workspace tables, HTTP calls, email, and a result or PDF.
- Keep API keys as encrypted workspace secrets, used as `{{secrets.NAME}}` in HTTP steps and hidden in run logs.
- Pass data between steps with references such as `{{trigger.text}}` or `{{steps.extract_skills.output.skills}}`. Independent branches run in parallel.
- Workflows are saved per workspace, checked before they run, and published as fixed versions.
- Runs execute on the server with live step status, retries, timeouts, cancel, "retry from the failed step" and "run from this step". They survive a server restart.
- Design and remaining work: [`workflow_engine_plan.md`](./workflow_engine_plan.md).

### AI models: bring your own key
Each workspace picks its models in **Settings → AI models**: the included models (the server's key), or its own API keys for Anthropic, OpenAI, Gemini, Mistral, DeepSeek, OpenRouter, Groq, xAI, Together or any OpenAI-compatible endpoint. Choose a default model and a different one per module if you like, and optionally fall back to the included models when a key fails. Keys are stored encrypted and never shown again (see `docs/setup.md`, section 7).

### Prompt Library
The workspace's versioned prompts, with {{variables}}, test runs on one or several models, and latency, token and cost metrics. It will supply the presets for workflow AI steps.

---

## Tech Stack

The platform is built on a modern, decoupled architecture ensuring high performance, type safety, and scalability.

| Layer | Technologies |
|-------|--------------|
| **Frontend** | Next.js 16 (App Router), React 19, TypeScript 5.7 |
| **Styling & UI** | Tailwind CSS 4, shadcn/ui, Base UI, React Flow, Lucide Icons |
| **Backend** | Python 3, FastAPI, Uvicorn, Pydantic |
| **AI & Orchestration** | LangGraph, LangChain, Google GenAI SDK |
| **Database & Vector Store** | PostgreSQL (users, workspaces, history, audit log; migrations with Alembic), ChromaDB (Embeddings) |
| **Authentication** | Clerk (`@clerk/nextjs`); the backend verifies Clerk session tokens on every request |
| **LLM Providers** | OpenRouter (Free/Pro models), Google Gemini |

---

## Architecture

```mermaid
graph TD
    subgraph Frontend [Next.js Frontend]
        UI[React Components]
        API_Routes[Next.js API Routes]
        CLI[AI-Reviewer CLI]
    end

    subgraph Backend [FastAPI Backend]
        Core[Core Logic & API Routers]
        RAG[RAG Pipeline]
        Agents[LangGraph Agents]
        Generators[Content Generators]
        Playground[Prompt Playground]
    end

    subgraph Services [External Services]
        LLM[OpenRouter / Google Gemini]
        Auth[Clerk Auth]
    end

    subgraph Data [Storage]
        SQLite[(SQLite Metadata)]
        Chroma[(ChromaDB Vectors)]
    end

    UI <--> API_Routes
    CLI <--> Core
    API_Routes <--> Core
    Core <--> RAG
    Core <--> Agents
    Core <--> Generators
    Core <--> Playground

    RAG <--> Chroma
    Agents <--> LLM
    Playground <--> LLM
    Generators <--> LLM
    
    UI <--> Auth
    Core <--> SQLite
```

---

## Project Structure

```text
ai-productivity-suite/
├── frontend/                     ← Next.js Application
│   ├── app/                      ← App Router (pages, API routes, modules)
│   ├── components/               ← React components (ui/, shared/, workflow/)
│   ├── lib/                      ← Utilities, auth context, hooks
│   ├── bin/                      ← Global CLI tools (e.g., ai-reviewer)
│   └── public/                   ← Static assets
│
├── backend/                      ← FastAPI Application
│   ├── app/
│   │   ├── core/                 ← LLM clients, configuration, SQLite setup
│   │   ├── routers/              ← API endpoints (chat, ingest, code-review, etc.)
│   │   ├── generators/           ← Content generators (flashcards, mindmaps)
│   │   ├── rag/                  ← RAG pipeline (embedders, retrievers, chroma store)
│   │   ├── web_research_agent/   ← LangGraph Web Research Agent logic
│   │   ├── code_review_agent/    ← LangGraph Code Review Agent logic
│   │   └── prompt_playground/    ← Prompt Playground backend
│   └── data/                     ← Runtime DBs (SQLite, ChromaDB)
│
└── DESIGN.md                     ← xAI-inspired design system documentation
```

---

## Getting Started

Follow these steps to get the suite running locally.

### 1. Clone the Repository
```bash
git clone https://github.com/your-username/ai-productivity-suite.git
cd ai-productivity-suite
```

### 2. Frontend Setup
Navigate to the frontend directory, install dependencies, and configure environment variables.
```bash
cd frontend
pnpm install

# Setup environment variables
cp .env.example .env.local
# Add your Clerk API keys in .env.local

# Start the Next.js development server
pnpm dev
```
The frontend will be available at [http://localhost:3000](http://localhost:3000).

### 3. Backend Setup
Open a new terminal, navigate to the backend directory, and install Python dependencies.
```bash
cd backend

# Create a virtual environment (optional but recommended)
python -m venv venv
source venv/bin/activate  # On Windows use `venv\Scripts\activate`

# Install dependencies
pip install -r requirements.txt

# Setup environment variables
cp .env.example .env
# Add your OpenRouter or Gemini API keys and your Clerk keys in .env

# Start Postgres (from the repo root) and create the tables
docker compose -f ../docker-compose.yml up -d db
alembic upgrade head

# Start the FastAPI server
uvicorn app.main:app --reload --port 8000
```
Workflow runs execute in the API process by default. To run them in a separate worker instead, set `WORKFLOW_WORKER=off` and start one or more workers with `python -m app.workflow_engine.worker`.

The backend API docs will be available at [http://localhost:8000/docs](http://localhost:8000/docs).

Sign-in (Clerk), importing old history and the GitHub App for pull request reviews are covered step by step in [`docs/setup.md`](./docs/setup.md).

### 4. Optional: CLI Installation
To use the Code Reviewer globally from your terminal:
```bash
cd frontend
npm link
ai-reviewer path/to/your/code.js
```

---

## Design System

The application utilizes a stunning **xAI-inspired design language**. 
- **Palette:** Near-black canvas (`#0a0a0a`) with striking white pill outlines and muted sunset/dusk gradient accents.
- **Typography:** Proprietary geometric sans (Universal Sans / Inter) paired with Geist Mono for technical labels and eyebrows.
- **Components:** High-contrast minimal interfaces, glassmorphic elements, and micro-animations designed to look "engineered-cosmic" and highly professional.
*For detailed design guidelines, please refer to the `DESIGN.md` file.*

---
<div align="center">
  <p>Built by AI Productivity Engineers.</p>
</div>
