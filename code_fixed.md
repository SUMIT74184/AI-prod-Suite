# Code Reviewer — Fixes Made on 2026-10-28

What was fixed in the Code Review Agent today, how it worked before and after, the limits of each fix, and what is still left to do.

Related docs: [`analysis.md`](./analysis.md) (the original bug list), [`deployment-plan.md`](./deployment-plan.md), [`multi-agent-architecture.md`](./multi-agent-architecture.md) (diagrams of the **old** pipeline, now out of date).

> **Status:** all changes are **uncommitted** (15 files). Every fix was tested with a fake LLM, FastAPI's TestClient or a local uvicorn server. **None has been tested against the real model or clicked through in a browser yet.**

---

## Summary

| # | Fix | Before | After |
|---|---|---|---|
| 1 | Merge the 5 specialist agents | 8–9 LLM calls in a row per review | **1 call** (web), 2 (CLI) |
| 2 | Timeouts and retries | One stuck call waited 90 s; any error ended the review | 40 s per attempt, one targeted retry, clear error |
| 3 | Empty reviews shown as perfect | Failed or halted runs showed "0 findings, score 100" | Shown as errors; score 0 shows as 0 |
| 4 | Prompt size limits | Up to 20 files, no size limit | 50 KB per file, 150 KB total, generated files skipped |
| 5 | Code in the URL | Snippet sent as `?code=` (~3× longer) | Sent in a POST body; 150 KB limit with a clear message |
| 6 | JSON parsing | Fence-only parser; most messy replies lost every finding | Tolerant parser; partial replies keep complete findings |
| 7 | Reviews after the tab closes | Kept calling the LLM until done | Stopped within ~0.5 s |
| 8 | `git clone` hang | No timeout; could hang forever | 60 s limit, killed on disconnect, no password-prompt hang |
| 9 | CLI sessions | One hardcoded `mock-session-id`; resume restarted the graph | UUID per session, LangGraph checkpointer, resume continues |
| 10 | Made-up fixes, ignored files | Fixes never saw the code; fetched files unused | Fixes must quote real code; fetched files in the prompt by path |
| 11 | Access token in the URL | `?token=` in the repo stream URL | Sent in a POST body; not in any URL or log |

---

## Before and after: the whole pipeline

```mermaid
flowchart LR
    subgraph BEFORE["Before — 8 to 9 LLM calls, one after another"]
        direction TB
        B0["Browser<br/>GET /stream?code=...<br/>GET /stream/repo?token=..."] --> B1
        B1["🔴 context_builder<br/>(web: could end the review early)"] --> B2
        B2["🔴 agent_bug"] --> B3["🔴 agent_security"] --> B4["🔴 agent_performance"] --> B5["🔴 agent_architecture"] --> B6["🔴 agent_quality"]
        B6 --> B7["⚪ validate + dedupe"] --> B8["🔴 aggregate_report"] --> B9["🔴 generate_fixes<br/>(never saw the code)"] --> B10["🔴 generate_tests<br/>(first 2000 chars)"]
        B10 --> B11(["complete<br/>1.5–5 min"])
    end

    subgraph AFTER["After — 1 LLM call on the web"]
        direction TB
        A0["Browser<br/>POST /jobs or /repo-jobs (code, token in body)<br/>GET /jobs/{id}/stream"] --> A1
        A1["⚪ context_builder<br/>(web: skipped, no LLM call)"] --> A2
        A2["🔴 combined_review<br/>all 5 lenses + summary + fixes + tests<br/>40 s timeout · 1 retry · cancellable"] --> A3
        A3["⚪ validate + dedupe"] --> A4["⚪ aggregate_report<br/>score + verified fixes"] --> A5(["complete"])
    end

    BEFORE ~~~ AFTER

    classDef llm fill:#fde2e2,stroke:#d33,color:#000
    classDef py fill:#eef,stroke:#88a,color:#000
    class B1,B2,B3,B4,B5,B6,B8,B9,B10,A2 llm
    class B7,A1,A3,A4 py
```

🔴 = LLM call  ⚪ = plain Python

---

## Fix 1 — Merge the 5 specialist agents into one call

**Before:** every review, even 10 lines, made up to 9 LLM calls one after another: `context_builder`, the 5 specialists, `aggregate_report`, `generate_fixes` and `generate_tests`. On the free nemotron model that took 1.5–5 minutes.

**What changed:**
- `specialist_agents.py`: the 5 agent nodes are replaced by one `combined_review_node`. One prompt covers bug, security, performance, architecture and quality. Each finding is still tagged with one of those 5 agents, so the UI's per-agent counts and filters still work.
- The same call returns the summary, refactoring tips, fixes and unit tests. `generate_fixes` and `generate_tests` were removed, and `aggregate_report` is now plain Python.
- `context_builder` makes no LLM call on the web path (`allow_tool_calls` flag). Only the CLI can send files back.
- Both frontend pages were updated to the new node names. The repo page was already out of date before today.

**After:** web review **1 call**, CLI review **2 calls**.

**Limits:**
- One large prompt that returns findings, fixes and tests produces a long reply. On a slow model, that single call can still take a while.
- Small CLI reviews still make 2 calls. `context_builder` is not skipped for small inputs.
- The quality of one combined prompt against 5 focused prompts has not been compared on real code.

---

## Fix 2 — Timeouts and retries

**Before:** each call waited up to 90 s. Any 429 or timeout ended the whole review and threw away findings already collected (Bug A).

**What changed:**
- `llm_client.generate_text` takes a `timeout` argument. It still defaults to 90 s for the other modules, and the code review uses 40 s.
- Each error is classified before deciding whether to retry:

```mermaid
flowchart TD
    CALL["🔴 combined_review call<br/>(40 s limit)"] --> OK{"reply OK?"}
    OK -->|"yes"| DONE(["findings"])
    OK -->|"no"| KIND{"what failed?"}
    KIND -->|"timeout"| R0["retry now"]
    KIND -->|"429 rate limit"| R1["wait Retry-After<br/>(max 10 s, default 5 s), retry"]
    KIND -->|"5xx / network / bad JSON"| R2["wait 2 s, retry"]
    KIND -->|"401 / 403 / 400"| FAIL["fail now:<br/>'check the API key and model name'"]
    R0 & R1 & R2 --> SECOND{"2nd attempt OK?"}
    SECOND -->|"yes"| DONE
    SECOND -->|"no"| ERR["error event with the reason<br/>(never a fake clean result)"]
```

**After:** the worst case is about 90 s before an error is shown (40 + 10 + 40 s), against up to ~13 min before. Since there is only one call, a failure can no longer throw away earlier findings.

**Limits:**
- The Gemini fallback ignores the timeout. The SDK call has no timeout set.
- Two attempts only. A provider that is rate limited for minutes still fails.
- Other modules (research, web research) still use the 90 s default with no retry.

---

## Fix 3 — Empty reviews no longer shown as perfect

**Before:**
- When `context_builder` asked for files on the web path, the graph ended after one call, showing 0 findings and a score of 100 (Bug B).
- Each page creates a placeholder result (0 findings, score 100). On any error it stayed on screen as a "perfect" review.
- `health_score || 100` showed a real score of 0 as 100 (Bug F).
- **The repo page read `bugs` and `security` keys the backend never sends, so repo reviews always showed 0 findings.** Tests were also read from the wrong key.

**What changed:**
- `runner.py`: a run is only reported as `complete` if it reached `finalize_review`.
- A model reply without a `findings` list counts as invalid, not as "no issues".
- Both pages clear the placeholder on every failure path, and use `?? 100` in place of `|| 100`.
- Repo page: security findings go to the Security tab, and everything else (bug, performance, architecture, quality) to the Bugs tab. History loading uses the same split, and tests are read from `generated_tests`.

**Limits:**
- The keep-alive "ping" event still causes a harmless console error in the snippet page (Bug G).
- The repo page only has Bugs and Security tabs, so performance, architecture and quality findings share the Bugs tab.

---

## Fix 4 — Limit how much code goes into the prompt

**Before:** a repo review read every source file, kept 20 with **no size limit**, and (before Fix 1) sent them to all 5 agents.

**What changed (`services/git_fetcher.py`):**

| Limit | Value |
|---|---|
| Max files | 20 |
| Per file | 50 KB (larger files skipped, checked before reading) |
| Total | 150 KB (~40k tokens) |
| Generated files | skipped by name (`.min.js`, `.d.ts`, `_pb2.py`, `.pb.go`, …), by header (`@generated`, `DO NOT EDIT`, …) or as minified (average line over 1,000 chars) |
| Extra skipped folders | `.next`, `.nuxt`, `coverage`, `site-packages`, `generated`, `__generated__` |

- Files are sorted by priority first, then read only until the limits are reached, so the scan no longer reads everything and discards most of it.
- The progress message says what was skipped, e.g. "Extracted 17 files (skipped 4 generated, 1 over 50 KB, 10 over the total size limit)".

**Limits:**
- Files over 50 KB are skipped, not truncated, so a large hand-written file is not reviewed at all.
- The `generated by` header check could catch a hand-written file with that phrase in its first 5 lines.
- The skip message is easy to miss. It disappears at the next progress step.
- Once the total is reached, a minified file is counted as "over the total size limit" instead of "generated".

---

## Fix 5 — Snippet code moved out of the URL

**Before:** `GET /stream?code=...`. URL encoding makes code about 3× longer, and servers and proxies cap URL length, so medium pastes failed with "Connection to review pipeline lost".

**What changed:**

```mermaid
sequenceDiagram
    participant B as Browser
    participant API as FastAPI
    participant J as Job store (memory, 5 min)
    participant W as Worker thread

    B->>API: POST /api/py/code-review/jobs {code}
    alt empty or over 150 KB
        API-->>B: 400 / 413 with a clear message
    else ok
        API->>J: store job
        API-->>B: {job_id}
        B->>API: GET /jobs/{job_id}/stream
        API->>J: take job (one use only)
        API->>W: start review
        W-->>B: SSE events → complete
    end
```

**Limits:**
- Waiting jobs live in memory, so the backend must stay at one worker process.
- A job never streamed is kept for up to 5 min.

---

## Fix 6 — Tolerant JSON parsing

**Before:** the parser only stripped a code fence at the very start or end. Any other formatting lost every finding (Bug J). One bad field crashed the whole review.

**What changed:**
- New `code_review_agent/json_parsing.py`, used by the review and `context_builder`:
  - It tries each `{` as a start and keeps the first object with the expected field. Prose and fences around the JSON no longer matter.
  - If that fails, it retries with trailing commas removed.
  - If the reply was cut off, it keeps every complete finding and marks the summary "The model's reply was cut off, so some findings may be missing."
- Findings are checked one by one. `"confidence": "high"` becomes 0.9, `major` becomes `high`, and bad items are dropped and logged.

| Model reply | Before | After |
|---|---|---|
| Fence plus prose after | lost | ✅ |
| `{` in prose before the JSON | lost | ✅ |
| Trailing commas | lost | ✅ |
| Cut off mid-reply | lost | ✅ complete findings kept, marked |
| One finding with a bad field | review crashed | ✅ |
| No JSON at all | error | error (after retry) |

**Limits:**
- The trailing-comma cleanup can change a `,]` inside fix code. It only runs when strict parsing fails.
- The deprecated `/api/py/code-review` endpoint (`services/code_reviewer.py`) still uses the old parser.

---

## Fix 7 — Stop reviews when the user leaves

**Before:** worker threads could not be cancelled. Closed tabs kept calling the LLM, using up the rate limit and slowing the next review.

**What changed:**

```mermaid
sequenceDiagram
    participant B as Browser
    participant R as SSE route
    participant W as Worker / graph
    participant L as OpenRouter (streaming)

    B->>R: open stream
    R->>W: start review with a cancel flag
    W->>L: streamed LLM call
    L-->>W: keep-alive lines / tokens
    B--xR: tab closed
    R->>R: finally: cancel.set()
    W->>W: flag checked on every streamed line
    W--xL: close connection (provider stops generating)
    Note over W: no retry, no further nodes, nothing saved
```

- `llm_client.generate_text_cancellable` streams the reply and checks the flag on every line. The 40 s limit covers the whole call.
- The flag is also checked between graph nodes, during the wait between retries, and after `git clone`.

**Tested:** real uvicorn plus a fake OpenRouter over real sockets. The provider saw the connection drop **0.53 s** after the tab closed, with 1 LLM request and no worker left running.

**Limits:**
- The Gemini fallback only notices a cancel between chunks.
- The CLI and `/run` paths do not stream, so they cannot notice a disconnect.
- Requires `langchain_core` (`RunnableConfig`), which comes with `langgraph`.

---

## Fix 8 — `git clone` timeout and cancel

**Before:** `subprocess.run` with no timeout. A slow host, or a private repo without a token (git waits for a password), could hang forever.

**What changed:**
- `Popen`, polled every 0.5 s. The clone is killed after **60 s** or when the browser disconnects.
- The whole process group is killed. The test showed `git`, `git` and `git-remote-http` running during a clone, and none after the kill.
- `GIT_TERMINAL_PROMPT=0`: a private repo without a token fails at once.
- git's output is discarded, since it can contain the token-bearing URL.

**Limits:**
- The process-group kill is Linux/macOS only. On Windows only `git` itself is killed.
- 60 s may be too short for a very large repo. It's a single setting.

---

## Fix 9 — Separate CLI sessions with a LangGraph checkpointer

**Before:** every CLI review was stored under the hardcoded `"mock-session-id"`, so two reviews at once overwrote each other (Bug D). Resuming restarted the graph and asked the LLM again whether it needed files.

**What changed:**

```mermaid
sequenceDiagram
    participant C as CLI
    participant O as /api/v1/review
    participant G as cli_graph + InMemorySaver

    C->>O: POST /cli {diff}
    O->>G: invoke(state, thread_id = new UUID)
    G->>G: 🔴 context_builder → needs files
    G->>G: await_tools: interrupt()
    O-->>C: {status: pending_tools, session_id, tool_calls}
    C->>C: read files locally
    C->>O: POST /tool_result {session_id, results}
    O->>G: invoke(Command(resume=results), same thread_id)
    G->>G: files stored by path → 🔴 combined_review → …
    O-->>C: {status: complete, session_id, findings, fixes}
    Note over G: session deleted when done, or after 30 min if abandoned
```

- `/tool_result` returns 404 for an unknown or finished session, 409 if the same session is resumed twice at once, and 502 when the review fails (before, a failure returned `complete` with no findings).
- The web graph has no checkpointer, so web reviews keep nothing in memory.

**Tested:** two sessions started and resumed at the same time each saw only their own diff and file, with one `context_builder` call per session.

**Limits:**
- `InMemorySaver`: a backend restart drops waiting sessions, and the backend must run one worker. `SqliteSaver` would fix that, but needs the `langgraph-checkpoint-sqlite` package.
- The shipped CLI (`bin/reviewer.mjs`) doesn't use these endpoints. It calls Gemini directly.
- Needs a recent `langgraph` (`interrupt`, `delete_thread`). Tested on 1.2.18. Versions are not pinned.

---

## Fix 10 — Verified fixes, fetched files used

**Before:** `generate_fixes` never saw the code, so `original_code` and `suggested_code` were guessed (Bug E). Files fetched by `context_builder` were stored as `file_<uid>` and never added to any prompt (Bug C).

**What changed:**
- Fixes come from the review call, which sees the full code (Fix 1). Fetched files are stored by path and added to the prompt (Fix 9).
- **New check:** a fix is kept only if its `original_code` appears in the reviewed code or a fetched file. Indentation is ignored and diff `+`/`-` markers are stripped. Fixes quoting code that isn't there, using `...`, or changing nothing are dropped. The finding itself is kept.
- Fetched files follow the same 50 KB / 150 KB limits.

**Limits:**
- The check proves the quoted code exists, not that the fix is correct.
- A real fix where the model reformatted the original line (for example quote style) is dropped.
- The CLI isn't told when a fetched file is skipped for size.

---

## Fix 11 — Access token moved out of the URL

**Before:** `GET /stream/repo?url=...&token=...`. The token ended up in server, proxy and browser history logs (Bug M1).

**What changed:** `POST /api/py/code-review/repo-jobs` with the URL and token in the body, then `GET /repo-jobs/{job_id}/stream`. The old route is removed. Each stream route only accepts its own job type.

**Tested:** on uvicorn with access logging on, the token reached the clone but appeared in no URL and no log line.

**Limits:**
- The token is still in `git clone`'s command line (`https://oauth2:TOKEN@…`). It's visible to `ps` on the server while the clone runs, and is written to the temporary clone's `.git/config` (the folder is deleted afterwards).
- The token stays in memory for up to 5 min if the stream is never opened.

---

## Still to fix

### Must do before going live
| Item | Where | Why |
|---|---|---|
| **No authentication on backend routes** | `backend/app/main.py`, all routers | Anyone who finds the URL can use up the LLM budget |
| **No rate limiting** | `backend/app/main.py` | Protects the budget from abuse and retry loops |
| **CORS allows every origin with credentials** | `main.py` (`allow_origins=["*"]`) | Unsafe |
| **Repo URLs not restricted** (Bug M3) | `services/git_fetcher.py` | Server will clone from any address, including internal ones |
| **Token in `git clone` command line** | `services/git_fetcher.py` | Visible in `ps`; use `http.extraHeader` via environment variables |
| **Hardcoded `http://localhost:8000`** | frontend (e.g. history loading in `code-reviewer/page.tsx`) | The deployed frontend can't reach it |
| **Unpinned `requirements.txt`** | `backend/requirements.txt` | New langgraph/chromadb releases can break deploys; today's code needs `interrupt` and `delete_thread` |
| **`hang_output.log` committed** | repo root | Request logs in git |

### Code Reviewer bugs still open
| Item | Where |
|---|---|
| **Test against the real model and in a browser** | Everything above was tested with fakes |
| Switch to a fast model (the biggest speedup in `analysis.md`) | `.env` (`OPENROUTER_MODEL`) |
| Ping events throw a console error (Bug G) | `code-reviewer/page.tsx` |
| Dedup key too broad: `line_ref + category` merges different issues (Bug K) | `post_processor.py` |
| Dead or confusing code (Bug L): unused `nodes.py` (546 lines), mock route `frontend/app/api/code-review/route.ts`, unused `tools.py` helpers, `/run` returns hardcoded fields, stale docstrings | several |
| Two default models (`config.py` vs `llm_client.py`) and a missing `.env.local` | `backend/app/core/` |
| CLI `reviewer.mjs` calls Gemini directly, not the backend | `frontend/bin/reviewer.mjs` |
| Gemini fallback ignores timeout and cancel | `llm_client.py` |
| Skip small-input `context_builder` call on the CLI (2 → 1 call) | `context_builder.py` |
| SSE polling adds ~0.5 s per event | `routers/code_review.py` |
| CLI sessions and jobs are in memory (one worker, lost on restart) | `graph.py` (`SqliteSaver`), `routers/code_review.py` |
| Tell the user when files were skipped (repo page message, CLI fetched files) | `integrations/page.tsx`, `context_builder.py` |

### Docs and other work
- `architecture.md` and `multi-agent-architecture.md` still describe the old 9-call pipeline, and the marketing components still show 5 separate agents.
- `architecture.md` line 157 vs 158 for `agent_quality` (now removed anyway).
- The other 4 modules (Research Assistant, Prompt Playground, Web Research Agent, Workflow Automation) have not been audited.
- **Commit today's changes**, ideally one commit per fix.
