# Workflow Engine — Architecture, API Design and Build Plan

Written 2026-11-12. Updated 2026-12-02: phases 0 to 4 are built. Section 1 says what exists and where the build differs from this plan; the rest of the document is the original design, corrected where the build changed it.

Contents: [1. Status](#1-status) · [2. Architecture](#2-architecture) · [3. API design](#3-api-design) · [4. Build plan](#4-build-plan) · [5. Decisions needed](#5-decisions-needed)

---

## 1. Status

| Phase | State |
|---|---|
| 0 Groundwork | Done. Clerk auth and workspaces, Postgres with Alembic, pinned requirements, and one limit on concurrent LLM calls for the whole backend (`LLM_MAX_CONCURRENCY`, in `core/llm_client.py`) |
| 1 Definitions and persistence | Done |
| 2 Engine, first version | Done |
| 3 Reliability | Done, including the follow-ups: large outputs in files, push-based live updates, frontend tests |
| 4 Triggers and remaining blocks | Done. Every block from the original mock is real |
| 5 Later | Not started |

**Where the code is.** Backend: `backend/app/workflow_engine/` (layout as in 2.9, plus `cron.py`, `ops.py`, `render.py` and `events.py`), `backend/app/routers/workflows.py`, migrations `0004_workflow_engine.py` and `0006_workflow_triggers_secrets_tables.py`. Tests: `backend/tests/test_workflows.py`, `test_workflow_triggers.py` and `test_llm_limit.py`; `frontend/lib/workflows/__tests__/` (Vitest, `pnpm test`). Frontend: `frontend/lib/workflows/`, `frontend/components/workflow/` (including `config-form.tsx`, `trigger-panel.tsx` and `workspace-data-dialog.tsx`) and `app/modules/workflow-automation/page.tsx`.

**Blocks.** Triggers: run manually, upload a document, webhook, schedule. AI step with seven tasks. Condition (Yes/No branches). Transform data, validate input, read from table, save to table. HTTP request, send email (SMTP). Show result, export PDF.

**Changes from the original plan.** The backend moved to Postgres and workspaces before this work started, so:

- Every table carries `workspace_id`. Viewers can read workflows and runs; editors can change and run them.
- The queue claims runs with `FOR UPDATE SKIP LOCKED` from the start, so several workers can share it now.
- `trigger.file_upload` and file upload came forward from phase 4 into phase 2, because the resume example needs them. The PDF and DOCX parsers moved from `rag/ingester.py` to `core/documents.py` so the engine can use them without loading the vector store.
- Validation errors use the codebase's existing shape: `422` with `detail = {"message", "errors": [{node_id, field, message}]}`, not the `{"error": …}` shape in 3.1.
- `workflow_runs` stores a copy of the definition it runs, so a run of the unpublished draft (the canvas's Run button) works the same way as a run of a version.
- Only runs of published versions send the existing `workflow_run.finished` Slack and Discord notification. Test runs from the editor don't.
- The worker runs inside the API process by default (`WORKFLOW_WORKER=inline`), or as `python -m app.workflow_engine.worker` with `WORKFLOW_WORKER=off`. On SIGTERM it hands its runs straight back to the queue.

**How phase 3's gaps were closed.**

- Step outputs over 256 KB are written to a JSON file under `WORKFLOW_FILES_DIR/_steps/`. The step row keeps a preview, `GET …/steps/{node}/output` serves the full file, and retention removes the files with the rest of a run's data. Reused steps get their own copy.
- Every run event sends `pg_notify`. One listener per API process wakes the SSE streams waiting on that run, so streams no longer poll every 0.4 s. If the listener is down, they fall back to reading the table every 5 s.
- The frontend has Vitest (`pnpm test`), with tests for the canvas/definition conversion, the graph helpers and the SSE reader (chunked events, reconnect with `Last-Event-ID`).

**Phase 4 decisions.**

- Secrets can only be used in fields marked for them: an HTTP step's URL, headers and body. That keeps them away from the AI provider and out of results. They are decrypted once per run, and their values are masked in stored step input and output, errors, events and results. Validation checks that every secret a workflow uses exists.
- A schedule's cron and time zone live in the trigger step, so they are versioned. Publishing creates or removes the schedule; pausing survives republishing. A schedule missed while no worker ran fires once, not once per missed time. Cron expressions run at most every 5 minutes. A due schedule over the workspace's run limits is skipped and the reason is shown.
- The webhook URL is per workflow and always starts the published version. Only the token's SHA-256 is stored. It can require an HMAC-SHA256 signature (`X-Signature-256`) keyed with a workspace secret, is rate-limited to 60 calls a minute, and honours `Idempotency-Key`.
- A condition's edges carry `source_handle: "true" | "false"`. A step whose incoming edges are all on the untaken branch is skipped, and the skip carries down the branch. A join runs when at least one incoming edge is live.
- Email goes through SMTP, so any provider works. Without `SMTP_HOST`/`SMTP_FROM` the block shows as unavailable with that reason. There are at most 10 recipients per step and `WORKFLOW_MAX_EMAILS_PER_DAY` per workspace.
- Workspace tables are one Postgres table (`workflow_table_rows`), capped at 10,000 rows and 50 tables per workspace. A save step that runs twice (after a crash) doesn't add a second row.
- Template fields have no length limit, because the limit would apply after templates are filled in; the saved definition is capped at 512 KB instead. This also fixed a phase 2 bug: an AI step fed a resume over 8,000 characters failed validation.

**Still to note:**

- The frontend passes `tsc` and its unit tests, but hasn't been clicked through in a browser.
- Email is tested with a fake SMTP sender, not a real mail server.
- The webhook URL is built from `SITE_URL`, so the Next.js `/api/py/*` rewrite must forward public POSTs to the backend.
- The webhook rate limit is kept in memory, per API process.
- Large outputs and PDFs are on local disk. Several API servers would need shared storage for `WORKFLOW_FILES_DIR`.
- Secret values shorter than 4 characters aren't masked, because masking them would mangle ordinary text.

---

## 2. Architecture

### 2.1 Main choices

| Choice | Decision | Reason |
|---|---|---|
| Engine | A small DAG executor of our own (about 300 lines, asyncio) | Workflows are defined by users at run time. LangGraph is built for graphs written in code, and its checkpoints would not give us the per-step run history, retries and "re-run from failed step" that we need to store in our own tables anyway |
| Queue | The `workflow_runs` table is the queue. A worker claims a run with `FOR UPDATE SKIP LOCKED` | No Redis, Celery or Temporal to deploy, and several workers can share the queue |
| Worker | A separate process (`python -m app.workflow_engine.worker`), with an in-process mode for development | Runs survive API restarts and are not tied to an HTTP request, which is the weakness of the code reviewer's in-memory jobs |
| Definitions | Versioned and immutable once published. A run pins the version it started on | Editing a workflow never changes a run in progress, and history stays explainable |
| Blocks | One registry on the backend. The frontend reads the catalog and builds the inspector forms from each block's JSON Schema | One source of truth in place of four hardcoded lists |
| Live status | An append-only `run_events` table. The SSE endpoint tails it and supports `Last-Event-ID` | Reconnects lose nothing, and it works with the worker in another process |
| Data between steps | Each step's output is stored as JSON. Later steps read it with templates such as `{{steps.extract.output.skills}}` | Simple to show in the UI and to resume from |

### 2.2 Components

```mermaid
flowchart LR
    subgraph FE["Next.js"]
        CAN["Canvas + inspector<br/>forms built from block schemas"]
        RUNV["Run view<br/>live step status, outputs, history"]
    end

    subgraph API["FastAPI"]
        R["routers/workflows.py<br/>CRUD · validate · publish · runs · SSE"]
        HOOK["webhook trigger route"]
    end

    subgraph ENG["workflow_engine (worker process)"]
        SCH["scheduler loop<br/>claims queued runs, fires cron"]
        EX["executor<br/>ready-set scheduling, retries, timeouts, cancel"]
        REG["block registry"]
        TPL["template resolver"]
        BL["blocks: trigger · ai · http · data · output"]
    end

    DB[("SQLite (WAL)<br/>workflows · versions · runs<br/>step_runs · run_events · secrets")]
    FS[("file store")]
    LLM["llm_client<br/>+ shared rate limiter"]
    EXT["external: HTTP, email"]

    CAN -->|"save, validate, publish"| R
    RUNV -->|"start run, SSE"| R
    R <--> DB
    HOOK --> DB
    SCH -->|"claim"| DB
    SCH --> EX
    EX --> REG --> BL
    EX --> TPL
    EX -->|"step results, events"| DB
    BL --> LLM
    BL --> EXT
    BL <--> FS
    R -. "tail run_events" .-> DB
```

### 2.3 Workflow definition

The definition is the contract between the canvas, the API and the engine.

```json
{
  "schema_version": 1,
  "nodes": [
    {"id": "trigger", "type": "trigger.file_upload", "name": "Upload resume",
     "config": {"accept": ["pdf", "docx"]}, "position": {"x": 0, "y": 0}},
    {"id": "extract", "type": "ai.prompt", "name": "Extract skills",
     "config": {"preset": "extract_skills", "input": "{{trigger.text}}", "output_format": "json"},
     "retry": {"max_attempts": 2}, "timeout_s": 60, "position": {"x": 0, "y": 140}},
    {"id": "notify", "type": "action.http_request", "name": "Post to ATS",
     "config": {"method": "POST", "url": "https://example.com/hook",
                "headers": {"Authorization": "Bearer {{secrets.ATS_TOKEN}}"},
                "body": {"skills": "{{steps.extract.output.skills}}"}},
     "position": {"x": 0, "y": 280}}
  ],
  "edges": [
    {"source": "trigger", "target": "extract"},
    {"source": "extract", "target": "notify"}
  ]
}
```

- `type` is a stable key and decides behaviour. `name` is the label the user can rename freely.
- `position` is stored for the canvas and ignored by the engine.
- Templates can read `trigger.*`, `steps.<id>.output.*`, `secrets.*` and `run.*`. The resolver only follows paths; it does not evaluate code.

### 2.4 Blocks

Each block is a Python class with a type key, a config schema, an output schema and one async `run(ctx, config) -> dict`. The 18 blocks in the mock reduce to a smaller set of real ones, because nine of them are the same LLM call with a different prompt.

| Mock blocks | Real block | Notes |
|---|---|---|
| (none today) | `trigger.manual` | Run button with an optional input form |
| Upload Resume, Upload Document | `trigger.file_upload` | Reuse the PDF and DOCX parsing behind `routers/ingest.py` if it can be separated from the router |
| (none today) | `trigger.webhook`, `trigger.schedule` | Phase 4 |
| Extract Skills, Analyze Text, Analyze Experience, Summarize, Generate Content, Generate Summary, Improve Resume | `ai.prompt` with presets | One executor. A preset is a stored prompt plus an output schema. Could later load prompts from the Prompt Playground |
| Fetch API Data, Webhook Call | `action.http_request` | These are the same block. Fetch is an action, not a trigger |
| Transform Data | `data.transform` | Field mapping and filtering with templates, no code |
| Validate Input | `data.validate` | JSON Schema check; fails the step with a readable error |
| Read Database, Save Database | `data.store_read`, `data.store_write` | A built-in per-user table store. No arbitrary connection strings in the first version |
| Send Email | `action.send_email` | Needs a provider (see section 5) |
| Export PDF | `output.export_pdf` | Renders markdown or HTML to a file in the file store |
| Display Result | `output.display` | Marks a value as the run's result for the UI |
| (none today) | `logic.condition` | Two outgoing handles, `true` and `false`. Phase 4 |

The README mentions "custom scripts". Running user code needs a sandbox, so it is left out until phase 5.

### 2.5 Execution model

```mermaid
stateDiagram-v2
    [*] --> queued: POST /runs, webhook or schedule
    queued --> running: worker claims the run
    running --> succeeded: all steps done
    running --> failed: a step failed after its retries
    running --> cancelled: cancel requested
    running --> queued: worker died, lease expired
    failed --> [*]
    succeeded --> [*]
    cancelled --> [*]
```

1. **Validate at publish, not at run time.** One trigger, no cycles, every node reachable from the trigger, every config valid against its block schema, every template pointing at an upstream step. A published version is known to be runnable.
2. **Ready-set scheduling.** A step is ready when all of its upstream steps have succeeded. All ready steps start together, up to a per-run limit (default 4). Independent branches run in parallel, and a step with two parents waits for both.
3. **Step states:** `pending`, `running`, `succeeded`, `failed`, `skipped`, `cancelled`. When a condition takes one branch, the other branch's steps are marked `skipped`, and a join runs if at least one parent succeeded and none failed.
4. **Retries and timeouts per step.** Defaults by block kind: AI and HTTP steps get 2 attempts with back-off, others get 1. Every step has a timeout.
5. **Failure policy.** Default: a failed step stops new steps from starting, lets running ones finish, and fails the run. Optional per step: `on_error: continue`.
6. **Cancel.** The API sets `cancel_requested`; the executor checks it between steps and cancels the running asyncio tasks. AI steps use the cancellable LLM call that already exists in `llm_client.py`.
7. **Crash recovery.** The worker holds a lease on each run and renews it every few seconds. A run whose lease has expired goes back to `queued`. The next worker reloads the finished `step_runs` and continues from the first step without a result.
8. **At-least-once.** After a crash a step can run twice. Blocks with outside effects (HTTP, email) send an idempotency key built from run id, node id and attempt, and the UI labels such steps so users know.

### 2.6 What makes it efficient

- Parallel branches, limited per run, with one shared limiter for LLM calls across the whole backend (the code reviewer needs the same limiter, so build it once in `llm_client.py`).
- The sync `llm_client` is called through `asyncio.to_thread`, so one worker handles many waiting steps.
- Step outputs are written once and read by reference. Outputs above 256 KB go to the file store and the step row holds a pointer.
- "Run from this step" in the editor reuses stored outputs of unchanged upstream steps, so testing the last step of a workflow does not repeat three LLM calls.
- The SSE endpoint sends small events (step id, status, timing), not the whole run state on every change.

### 2.7 Data model

| Table | Key columns |
|---|---|
| `workflows` | `id`, `workspace_id`, `created_by`, `name`, `description`, `status` (draft, active, archived), `draft_definition`, `published_version`, `updated_at` |
| `workflow_versions` | `workflow_id`, `version`, `definition`, `created_at` · unique on (`workflow_id`, `version`) |
| `workflow_runs` | `id`, `workspace_id`, `workflow_id`, `version` (null for a draft run), `definition` (the copy it runs), `user_id`, `status`, `trigger_type`, `input`, `result`, `error`, `error_node_id`, `from_node`, `reused_from_run_id`, `cancel_requested`, `lease_owner`, `lease_expires_at`, `claims`, `event_seq`, `idempotency_key`, `created_at`, `started_at`, `finished_at` |
| `step_runs` | `run_id`, `node_id`, `block_type`, `status`, `attempt`, `input`, `output`, `error`, `started_at`, `finished_at` · unique on (`run_id`, `node_id`) |
| `run_events` | `run_id`, `seq`, `type`, `node_id`, `payload`, `created_at` · primary key (`run_id`, `seq`) |
| `workflow_secrets` | `workspace_id`, `name`, `ciphertext`, `updated_at` · unique on (`workspace_id`, `name`). Encrypt with the existing `core/crypto.py` |
| `workflow_schedules` | `workflow_id`, `cron`, `timezone`, `next_run_at`, `enabled` |
| `workflow_hooks` | `workflow_id`, `token_hash`, `created_at` |
| `workflow_files` | `id`, `workspace_id`, `user_id`, `name`, `mime`, `size`, `path`, `created_at` |

Old `run_events` and step inputs and outputs are deleted after a retention period (30 days is a reasonable start).

### 2.8 Safety limits

| Risk | Control |
|---|---|
| HTTP block reaching internal services | Allow only `http` and `https`, resolve the host, refuse private, loopback and link-local addresses, connect to the resolved address, do not follow redirects to refused addresses |
| Secrets leaking | Encrypted at rest with a key from the environment. Never returned by the API. Resolved values are masked in stored step inputs, events and logs |
| Public webhook trigger abuse | Long random token per workflow, stored hashed. Optional HMAC signature check. Rate limit per token |
| Runaway cost | Limits per user: nodes per workflow (50), concurrent runs (3), run duration (15 min), runs per day, LLM calls per run |
| Prompt injection through uploaded documents | AI block puts instructions in a system message and the document in a delimited user message. Outputs are treated as data by later steps, never as templates |
| One user reading another's runs | Every query filters on the authenticated user id |

### 2.9 Code layout

```
backend/app/workflow_engine/
    schema.py        definition models (pydantic)
    validator.py     graph and config checks
    registry.py      block base class and catalog
    templating.py    path resolver, secret masking
    executor.py      one run: scheduling, retries, cancel
    worker.py        claim loop, leases, cron
    store.py         all SQL for the tables above
    events.py        append and tail run_events
    blocks/          trigger.py  ai.py  http.py  data.py  output.py
backend/app/routers/workflows.py
frontend/lib/workflows/   api client, definition types, schema-to-form
```

---

## 3. API design

### 3.1 Conventions

- Everything is under `/api/py/…`, which the existing Next.js rewrite already proxies.
- Separate prefixes keep fixed paths from colliding with `/{workflow_id}`: `workflows`, `workflow-blocks`, `workflow-runs`, `workflow-secrets`, `workflow-files`, `workflow-hooks`.
- The user and workspace come from the auth session (`X-Workspace-Id`), never from the body.
- Errors use the codebase's shape: `{"detail": "…"}`, and for validation `422 {"detail": {"message", "errors": [{node_id, field, message}]}}`.
- Lists use `?limit=&cursor=` and return `{"items": […], "next_cursor": "…"}`.
- Starting a run returns `202` at once. Progress comes over SSE or by polling the run.

### 3.2 Catalog

| Method and path | Purpose | Returns |
|---|---|---|
| `GET /api/py/workflow-blocks` | All block types | `[{type, kind, name, description, icon, config_schema, output_schema, presets}]` |

The canvas builds its picker and inspector from this, replacing the hardcoded lists.

### 3.3 Workflows

| Method and path | Purpose | Notes |
|---|---|---|
| `POST /api/py/workflows` | Create | Body `{name, description?, definition?}` → `201` with the workflow |
| `GET /api/py/workflows` | List mine | `?status=&q=` · items carry last run status and time |
| `GET /api/py/workflows/{id}` | Get one with its draft definition | `404` if not mine |
| `PUT /api/py/workflows/{id}` | Save the draft | Body includes the `updated_at` it was loaded with. `409` if someone saved since. Invalid drafts are allowed |
| `DELETE /api/py/workflows/{id}` | Archive | Runs are kept. `409` while a run is active |
| `POST /api/py/workflows/{id}/validate` | Check the draft | `200 {valid, errors: [{node_id, field, message}]}` so the canvas can mark the node |
| `POST /api/py/workflows/{id}/publish` | Freeze the draft as a new version | `422` with the same error list when invalid |
| `GET /api/py/workflows/{id}/versions` | Version history | `[{version, created_at}]` |
| `GET /api/py/workflows/{id}/versions/{n}` | One version's definition | Used by the run view and for restore |

### 3.4 Runs

| Method and path | Purpose | Notes |
|---|---|---|
| `POST /api/py/workflows/{id}/runs` | Start a run | Body `{input?, version?: "draft" \| n, from_node?, reuse_run_id?}`. Default version is the published one. `Idempotency-Key` header: a repeat returns the first run. `202 {run_id, status: "queued"}` · `429` when over a limit |
| `GET /api/py/workflows/{id}/runs` | Run history | `?status=&cursor=` |
| `GET /api/py/workflow-runs/{run_id}` | Run with all steps | `{id, status, version, trigger_type, started_at, finished_at, result, error, steps: [{node_id, status, attempt, started_at, finished_at, error}]}` |
| `GET /api/py/workflow-runs/{run_id}/steps/{node_id}` | One step's input and output | Kept out of the run payload because they can be large. Secrets masked |
| `GET /api/py/workflow-runs/{run_id}/events` | Live events (SSE) | Honours `Last-Event-ID`. Closes after the final event |
| `POST /api/py/workflow-runs/{run_id}/cancel` | Request cancel | `202` · `409` if already finished |
| `POST /api/py/workflow-runs/{run_id}/retry` | New run that reuses the succeeded steps and starts at the failed one | `202 {run_id}` |

SSE events, each with `id: <seq>`:

```
event: run.started      data: {"run_id": "…"}
event: step.started     data: {"node_id": "extract", "attempt": 1}
event: step.succeeded   data: {"node_id": "extract", "duration_ms": 4210, "preview": "12 skills"}
event: step.failed      data: {"node_id": "notify", "attempt": 2, "error": "HTTP 503", "will_retry": false}
event: step.skipped     data: {"node_id": "email"}
event: run.succeeded    data: {"duration_ms": 6120}
event: run.failed       data: {"node_id": "notify", "error": "HTTP 503"}
event: run.cancelled    data: {}
```

### 3.5 Triggers

| Method and path | Purpose | Notes |
|---|---|---|
| `POST /api/py/workflows/{id}/hook` | Create or rotate the webhook URL | Returns the full URL once; only a hash is stored |
| `DELETE /api/py/workflows/{id}/hook` | Disable the webhook | |
| `POST /api/py/workflow-hooks/{token}` | Public trigger | No session. Body becomes `trigger.body`. `202 {run_id}` · `404` for an unknown token · `429` when rate limited |
| `PUT /api/py/workflows/{id}/schedule` | Set a schedule | Body `{cron, timezone, enabled}` · returns `next_run_at` |
| `DELETE /api/py/workflows/{id}/schedule` | Remove the schedule | |

### 3.6 Secrets and files

| Method and path | Purpose | Notes |
|---|---|---|
| `GET /api/py/workflow-secrets` | List names | Never values |
| `PUT /api/py/workflow-secrets/{name}` | Set or replace | Body `{value}` |
| `DELETE /api/py/workflow-secrets/{name}` | Remove | `409` with the list of workflows that use it, unless `?force=true` |
| `POST /api/py/workflow-files` | Upload a file for a file trigger | Multipart. Size and type limits. Returns `{file_id}` to pass as run input |
| `GET /api/py/workflow-files/{file_id}` | Download an input or an exported file | Owner only |

---

## 4. Build plan

Each phase ends with something a user can do that they could not do before.

### Phase 0 — Shared groundwork ✅

- Authentication on the backend, with the user id taken from the session. Also needed by the code reviewer.
- SQLite: WAL mode and `foreign_keys = ON` in `get_db()`.
- One rate limiter for all LLM calls in `llm_client.py`.
- Pin `requirements.txt`.

### Phase 1 — Definitions and persistence ✅

- Backend: `schema.py`, `validator.py`, `registry.py` with the block list and schemas (no executors yet), `store.py`, and the catalog, workflow CRUD, validate, publish and version routes.
- Frontend: node data becomes `{type, name, config}`; load and save through the API in place of `localStorage`; picker and inspector built from the catalog; validation errors shown on the node.
- Tests: validator cases (cycle, two triggers, unreachable node, bad template reference, bad config).
- **Result:** workflows are saved on the server, configured per step, and checked before publishing.

### Phase 2 — Engine, first version ✅

- `executor.py` with ready-set scheduling, the step and run tables, `events.py` and the SSE route, start and cancel routes. Worker runs in-process for now.
- Blocks: `trigger.manual`, `trigger.file_upload`, `ai.prompt` with the seven presets, `action.http_request` with the address checks, `output.display`.
- `templating.py` with secret masking.
- Frontend: the Run button calls the API; node status comes from SSE; a step's input and output open in the panel; run history list.
- Tests: executor with fake blocks (order, parallel branches, join, failure stops the run, cancel), SSE resume with `Last-Event-ID`.
- **Result:** the resume example (upload, extract skills, summarise, show result) runs for real.

### Phase 3 — Reliability ✅

- Separate worker process, leases and recovery of runs after a crash.
- Retries with back-off, timeouts, `on_error: continue`.
- Retry from the failed step, and "run from this step" in the editor.
- Per-user limits, idempotency keys on run start and on outgoing calls, retention clean-up.
- Structured log line per step with duration and, for AI steps, model and token counts.
- Tests: kill the worker mid-run and confirm the run finishes without repeating completed steps.
- **Result:** runs survive restarts and failures are recoverable without starting over.

### Phase 4 — Triggers and the remaining blocks ✅

- Secrets API and `{{secrets.*}}`.
- `trigger.webhook` and `trigger.schedule` (the worker loop fires due schedules).
- `logic.condition` with skipped-branch handling.
- `data.transform`, `data.validate`, `data.store_read`, `data.store_write`, `action.send_email`, `output.export_pdf`.
- Frontend: trigger settings, secrets page, condition node with two handles.
- **Result:** workflows run without someone pressing the button, and all blocks shown in the mock are real.

### Phase 5 — Later

- For-each over a list, with a concurrency limit.
- Approval step: the run waits for a person to continue it.
- Sub-workflows, and using the code reviewer and web research agents as blocks.
- Script block in a sandbox.
- Postgres, and more than one worker.
- Template gallery.

### Order and dependencies

```mermaid
flowchart LR
    P0["0 Groundwork"] --> P1["1 Definitions"] --> P2["2 Engine v1"] --> P3["3 Reliability"] --> P4["4 Triggers + blocks"] --> P5["5 Later"]
    P1 -. "frontend can start on the canvas changes as soon as the catalog route exists" .-> P2
```

Phases 1 and 2 are the core. Phase 3 should come before phase 4, because webhook and scheduled runs happen with nobody watching and need recovery to be in place.

---

## 5. Decisions needed

| Question | Suggested answer | Affects |
|---|---|---|
| How will users sign in on the backend? | Verify the frontend's session token in a FastAPI dependency | Phase 0, everything after |
| Single server for now? | Yes. SQLite and one worker, with the design above leaving room for Postgres | Phases 2 and 3 |
| Email provider for `action.send_email`? | Decided: SMTP, so any provider works (`SMTP_*` settings) | Phase 4 |
| Is "Read/Save Database" the built-in store, or users' own databases? | Decided: the built-in store (workspace tables). Outside databases need connection secrets and network rules | Phase 4 |
| Are custom scripts required soon? | No, defer. Templates and `data.transform` cover most cases | Phase 5 |
