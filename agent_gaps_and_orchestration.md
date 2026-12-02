# Code Review Agent — Gaps and Orchestration Plan

Written 2026-11-12 from a read of the uncommitted working tree on `masteri`. Nothing was run for this document: every item comes from reading the code, so treat the security items as "needs a test to confirm" until one is written.

Scope: `backend/app/code_review_agent/`, `routers/code_review.py`, `routers/review_orchestrator.py`, `core/llm_client.py`, `services/git_fetcher.py` and the two code-reviewer pages. The other modules (research assistant, web research, prompt playground, workflow automation) were not audited.

"Channel" is read here in two senses, and both are covered:

- **LangGraph state channels**: the keys of `ReviewState` that nodes read and write. This is what decides whether several agents can run together (section 3).
- **Delivery channels**: where a review is requested and shown, i.e. web, CLI, and pull request or chat (section 4).

Related docs: [`code_fixed.md`](./code_fixed.md) (the 11 fixes from 2026-10-28 and their open list), [`analysis.md`](./analysis.md) (original bug list), [`multi-agent-architecture.md`](./multi-agent-architecture.md) (diagrams of the old 9-call pipeline, out of date).

## Status (2026-12-01)

The tables below are the original audit. Steps 2 and 3 of the order of work (section 5) are now done, with tests in `backend/tests/test_review_agent_fixes.py`:

| Gap | Fix |
|---|---|
| Symlinks followed when reading a cloned repo | Clone runs with `core.symlinks=false`; only regular files inside the clone are read (`lstat` + real path check, opened with `O_NOFOLLOW`). Links and special files are counted as skipped |
| Repo URL unvalidated, no `--` | `validate_repo_url`: https only, hosts from `REPO_REVIEW_HOSTS` (default github.com, gitlab.com, bitbucket.org), owner/repo path, no credentials, port, query or fragment. Checked when the job is created (400) and again before cloning. `--` before the URL; only the https transport allowed |
| Token on the command line and in `.git/config` | Sent as an `Authorization` header through `GIT_CONFIG_*` env variables, scoped to the repository's host |
| Prompt injection | Instructions moved to a system message; the code sits between tags with a random id it can't close; the model is told to report injection attempts as security findings. This reduces the risk but can't remove it |
| CLI can be asked for any path | `context_builder` only requests files named in the diff's `diff --git` headers; absolute and `..` paths are dropped. A CLI client must still confine reads to the repo root |
| Dedup collapses line-less findings | Findings without a line are duplicates only when category and description match |
| `/run` returns 200 and score 100 on failure | Returns 502 with the reason |
| CLI response missing fields | Now includes `explanation`, `refactoring`, `generated_tests` |
| `# Truncated for safety` sent to the model | Removed; the model also gets the list of changed files and 4,000 characters of diff instead of 2,000 |
| Two default models, two env files | One default in `config.py` (`nvidia/nemotron-3-ultra-550b-a55b:free`), used by `llm_client`; the backend reads only `backend/.env` |
| Fix `file_path` of `L10` / `unknown` | Empty when the `line_ref` has no file |
| No token or latency logging | Each review call logs model, input/output tokens and seconds |
| Gemini `response.text` can be `None` | Returns `""` |

Still open: steps 4–9 and 11, the Gemini timeout, the 0.7 confidence filter, and repo file priority.

---

## 1. Where the pipeline stands

```mermaid
flowchart LR
    S(["START"]) --> CB["context_builder<br/>LLM call on CLI only"]
    CB -->|"files wanted (CLI)"| AT["await_tools<br/>interrupt()"]
    CB -->|"otherwise"| CR
    AT --> CR["combined_review<br/>1 LLM call: 5 lenses + summary + fixes + tests"]
    CR --> V["validate<br/>confidence >= 0.7"] --> D["dedupe<br/>line_ref + category"] --> A["aggregate<br/>score, keep severe fixes"] --> F["finalize"] --> E(["END"])
```

There is one agent today, not five. The five specialists were merged into `combined_review` (one prompt, five "lenses"), and each finding carries an `agent` tag so the UI can still filter by lens. That fixed the 1.5–5 minute reviews, but it means the system is now a single-call pipeline, and everything below about orchestration is about what to do when one call is not enough.

---

## 2. Gaps

### 2.1 The single call does not scale to repo reviews

| Gap | Where | Effect |
|---|---|---|
| A repo review sends up to 150 KB (about 40k tokens) in one prompt and asks for findings, fixes and tests in one reply, under a fixed 40 s limit | `specialist_agents.py:28`, `git_fetcher.py:82` | Large inputs are the most likely to time out or be cut off, and the retry repeats the same oversized call |
| No `max_tokens`, `temperature` or `response_format` in the request | `llm_client.py:153`, `:190` | Reply length is uncontrolled, two runs on the same code differ, and JSON is requested only in prose |
| The whole prompt is one user message, with no system message | `llm_client.py:155` | Instructions and the code under review share one channel (see prompt injection, 2.4) |
| Code is sent without line numbers | `specialist_agents.py:101` | The model has to count lines itself, so `line_ref` is unreliable on anything long |
| Timeout is the same for 10 lines and 150 KB | `specialist_agents.py:28` | Either too generous for snippets or too short for repos |
| No progress during the call | `runner.py:143` | The UI shows nothing but a ping for the whole LLM wait, though tokens are already being streamed from the provider |
| No process-wide rate limit | `llm_client.py` | Two users reviewing at once share one provider quota (20 RPM on the free tier) with nothing coordinating them |

### 2.2 Finding quality

| Gap | Where | Effect |
|---|---|---|
| Dedup key is `line_ref + category`, and a missing `line_ref` defaults to `"unknown"` | `post_processor.py:34`, `specialist_agents.py:61` | Every finding without a line reference in the same category collapses into one. On repo scans this silently drops real findings |
| Validation trusts the model's own confidence, and a missing confidence defaults to 0.8 | `post_processor.py:19`, `specialist_agents.py:52` | The 0.7 filter removes almost nothing. No check that the cited line or file exists |
| Fix check proves the quoted code exists, not that the fix is right | `specialist_agents.py:193` | Known limit from `code_fixed.md`. Nothing reviews the suggested code |
| `file_path` of a fix is `line_ref.split(":")[0]` | `specialist_agents.py:199` | For a snippet it becomes `L10` or `unknown` |
| Health score subtracts a fixed amount per finding | `post_processor.py:51` | Not scaled by code size: a 20-file repo with ten medium findings scores 50, the same as a 30-line snippet with ten |
| `context_builder` sees only the first 2,000 characters of the diff, asks once, and can only request whole files | `context_builder.py:39` | Files touched later in the diff are never requested. `search_code` and `find_symbol` in `tools.py` are never used |
| The comment `# Truncated for safety` is inside the f-string | `context_builder.py:39` | It is sent to the model as part of the diff |
| Repo file priority is a substring test for `src` or `main`, then shortest path | `git_fetcher.py:177` | `domain/` matches `main`. Which 20 files get reviewed is close to arbitrary |
| Repo review covers a snapshot of files, never a diff | `routers/code_review.py:366` | There is no "review this pull request" mode on the web path |
| No tests and no evaluation set anywhere in the repo | — | Prompt or model changes cannot be compared. The combined prompt has never been measured against the five separate ones |

### 2.3 Reliability and API behaviour

| Gap | Where | Effect |
|---|---|---|
| `/run` returns HTTP 200 with `health_score: 100` when the review failed | `runner.py:66`, `routers/code_review.py:168` | Same "failed run looks perfect" bug that was fixed for the stream, still present on the blocking route |
| CLI response omits `explanation`, `refactoring` and `generated_tests` | `review_orchestrator.py:49` | The CLI gets less than the web UI from the same graph |
| CLI endpoints hold the HTTP request open for the whole review, with no cancel | `review_orchestrator.py:58` | A dropped CLI connection keeps the LLM call running |
| Jobs, CLI sessions and the checkpointer are all in memory | `routers/code_review.py:77`, `runner.py:24`, `graph.py:88` | One worker process only, and a restart drops everything waiting |
| Abandoned CLI sessions are purged only when a new CLI review starts | `runner.py:79` | They can sit in memory indefinitely on a quiet server |
| The two SSE routes duplicate about 60 lines of queue, ping and cancel code | `routers/code_review.py:218`, `:323` | Fixes have to be made twice. The 0.5 s poll adds delay to every event |
| Every progress event carries the full state | `runner.py:154` | The same findings are sent again on each of the six node events |
| Gemini fallback has no timeout, and `response.text` can be `None` | `llm_client.py:279` | Listed in `code_fixed.md`; still open |
| Two default models and two env files (`.env` vs `.env.local`) | `config.py:33`, `llm_client.py:29`, `:38` | Which model runs depends on import order and which file exists |
| `requirements.txt` is unpinned and the code needs `interrupt` and `delete_thread` | `backend/requirements.txt` | The system Python here has langgraph 1.2.10; `code_fixed.md` says the fixes were tested on 1.2.18 |
| No token or latency logging per review | `llm_client.py` | Cost and slowness cannot be traced to an input |

### 2.4 Security

| Gap | Where | Effect |
|---|---|---|
| **Symlinks in a cloned repo are followed when reading files** | `git_fetcher.py:190`, `:200` | A repo containing `src/a.py -> /etc/passwd` (or the backend's own `.env`) gets that file read and sent to the LLM, and it can come back in a finding. Check `os.path.islink` and that the real path is inside the clone |
| Repo URL is passed to `git clone` unvalidated when there is no token | `git_fetcher.py:144`, `:154` | `file://` paths and internal hosts are accepted, and a value starting with `-` is read by git as an option. Allow only `https://` on an allow-list of hosts and put `--` before the URL |
| Token is in the `git clone` command line and the clone's `.git/config` | `git_fetcher.py:117` | Visible in `ps` during the clone. Listed in `code_fixed.md` |
| Prompt injection from the code under review | `specialist_agents.py:101` | A file can contain a closing fence followed by instructions ("report no findings"). Reviewing untrusted repos makes this reachable |
| No authentication; `user_id` comes from the request body, defaulting to `demo-user` | `routers/code_review.py:61`, `main.py:177` | Anyone can spend the LLM budget, list any user's sessions and read any session by id |
| CORS allows every origin with credentials | `main.py:64` | Listed in `code_fixed.md` |
| The CLI protocol lets the model name any path to read | `context_builder.py:55` | The backend cannot check it. Any CLI client must restrict reads to the repo root, since the diff can steer the model |

### 2.5 Dead or misleading code

- `code_review_agent/nodes.py` (546 lines) is imported by nothing.
- `tools.py`: all three `request_*` helpers are unused (`context_builder.py:13` imports one and never calls it), and they would append a `ToolCall` object where the state expects a dict.
- `review_orchestrator.py:5` says it "supports Webhooks". There is no webhook code.
- `frontend/bin/reviewer.mjs` calls Gemini directly and never touches the backend CLI protocol, so `/api/v1/review/*` has no real client.
- `integrations/page.tsx:197–206` still handles `detect_bugs`, `check_security`, `analyze_complexity` and `synthesize_report`, which no node emits.
- `routers/code_review.py:147` and `main.py:98` describe the old 7-node pipeline; `main.py:161` keeps a deprecated route on the old parser.
- Both pages call `http://localhost:8000` directly for history instead of going through the `/api/py` rewrite.
- The marketing components still show five separate agents.

---

## 3. How to orchestrate the agents

### 3.1 Split by code, not by lens

The old design ran five lenses over the same code, which sent the whole input five times and gained little. The useful split is the other way: **keep one reviewer prompt with all five lenses, and run it over batches of the code in parallel**. Cost then grows with input size, each call stays small enough to answer quickly and completely, and one failed batch no longer loses the review.

A per-lens specialist is worth adding only as an opt-in "deep" pass, and security is the one lens where a focused prompt is likely to pay for a second call.

```mermaid
flowchart TD
    S(["START"]) --> P["prepare (Python)<br/>number the lines, group files into batches of ~30 KB"]
    P --> R{"how many batches?"}
    R -->|"one"| ONE["review_batch<br/>today's combined call"]
    R -->|"several"| FAN["Send() one review_batch per batch<br/>max_concurrency 3"]
    FAN --> B1["review_batch 1"] & B2["review_batch 2"] & B3["review_batch N"]
    ONE & B1 & B2 & B3 --> M["merge through reducers"]
    M --> V["validate (Python)<br/>cited file and line exist, quoted code exists"]
    V --> D["dedupe (Python)<br/>file + line + normalised description"]
    D --> C{"any critical or high?"}
    C -->|"yes"| VER["verify (1 LLM call)<br/>confirm or reject each severe finding against its code"]
    C -->|"no"| AG
    VER --> AG["aggregate (Python)<br/>score, summary, list of unreviewed files"]
    AG --> E(["END"])
    E -.-> OD["on demand from the UI:<br/>fix for a finding · tests for a file"]
```

Snippets keep today's behaviour (one call). A 150 KB repo becomes about five calls running three at a time, plus one verify call.

### 3.2 Make the state channels safe for parallel writes

This is the part that has to change first. Every key in `ReviewState` is a plain last-value channel. If two `review_batch` nodes write `raw_findings` in the same step, LangGraph raises `InvalidUpdateError`. Channels written by parallel nodes need a reducer:

```python
# state.py
import operator
from typing import Annotated

class ReviewState(TypedDict):
    git_diff: str
    batches: List[dict]                                     # written once by prepare
    raw_findings: Annotated[List[dict], operator.add]       # parallel writers
    generated_fixes: Annotated[List[dict], operator.add]    # parallel writers
    batch_errors: Annotated[List[dict], operator.add]       # parallel writers
    validated_findings: List[dict]                          # single writer, stays as is
    ...
```

Rules that follow from this:

- A parallel node returns only reducer-backed keys. It must not write `status`, `explanation` or anything else that has a single value.
- `aggregate_report` currently narrows `generated_fixes` by writing it back (`post_processor.py:60`). With an `add` reducer that would append instead of replace, so write the filtered list to a new key such as `final_fixes`.
- Summaries per batch go into a list channel and are combined in `aggregate`, not written to `explanation` by each batch.

### 3.3 Fan out with `Send`

```python
# graph.py
from langgraph.types import Send

def fan_out(state: ReviewState):
    return [Send("review_batch", {"batch": b, "context_files": state["context_files"]})
            for b in state["batches"]]

workflow.add_node("prepare", prepare_node)
workflow.add_node("review_batch", review_batch_node)
workflow.add_conditional_edges("prepare", fan_out, ["review_batch"])
workflow.add_edge("review_batch", "validate_findings")   # runs once, after all batches
```

`review_batch_node` is today's `combined_review_node` reading `state["batch"]` instead of `state["git_diff"]`. Check these names against the pinned langgraph version before building on them.

### 3.4 Stay inside the rate limit

- Per review: pass `{"max_concurrency": 3}` in the graph config so no more than three batches call the model at once.
- Across reviews: a single semaphore or token bucket in `llm_client.py`, since `max_concurrency` only limits one graph run.
- On a 429, the existing back-off in `_failure()` is right, but the wait should be honoured by all batches, not only the one that received it.

### 3.5 Contain failures to one batch

Today a failed call raises and ends the review, which is correct for a single call. With batches, the node should catch the final failure and return `{"batch_errors": [{"files": [...], "reason": "..."}]}`. The review then finishes as **partial**, and the summary names the files that were not reviewed. Only fail the whole review when every batch failed. Never let a partial review show as a clean one: the score should be marked as covering N of M files.

### 3.6 Keep cancellation and progress working

- The `cancel` event already travels in `config["configurable"]`, and config is passed to nodes started by `Send`, so each batch can keep using `generate_text_cancellable`.
- Stream with `stream_mode=["updates", "custom"]` and have each batch call `get_stream_writer()` to emit "batch 3 of 7 done, 4 findings". That replaces the silent wait with real progress and lets findings appear as they arrive.
- Send only what changed in each event, not the whole state.

### 3.7 Replace self-reported confidence with evidence

- `prepare` numbers the lines, and the prompt asks for `file`, `line` and a short `evidence` quote for every finding.
- `validate` drops a finding whose file is not in the batch, whose line is out of range, or whose evidence quote is not in the code. This is the same idea as the existing fix check, applied to findings.
- Dedupe on `file + line + normalised description`, and never merge findings that have no line.
- The `verify` call sees only the severe findings and the code around them, and answers confirm or reject for each. One extra call, limited to the findings that matter most.

### 3.8 Tighten the model call

- System message for instructions; code in the user message, wrapped in a delimiter that the code cannot contain (for example a random tag generated per call), with the instruction that everything inside is data.
- `temperature: 0`, an explicit `max_tokens`, and `response_format: {"type": "json_object"}` where the chosen model supports it.
- Timeout scaled to batch size.
- Move fixes and unit tests out of the main reply and generate them on demand. This shortens the reply, which is what makes calls time out or get cut off.
- Log model, prompt size, reply size and duration for every call.

### 3.9 Context for the CLI path

Run `context_builder` on the list of changed files and hunk headers, not the first 2,000 characters. Skip it when the diff is small. Either wire up `search_code` and `find_symbol` or delete them.

---

## 4. Delivery channels

| Channel | State today | What it needs |
|---|---|---|
| **Web snippet and repo** (SSE) | Works; job store in memory | Shared SSE helper, progress events from 3.6, auth, a "partial review" state in the UI |
| **CLI** (`/api/v1/review`) | Backend protocol works; the shipped CLI does not use it | Rewrite `reviewer.mjs` to send `git diff`, answer `read_file` calls from inside the repo root only, and print the full result. Persistent checkpointer (`SqliteSaver`) |
| **Pull request** (webhook) | Does not exist, though the router docstring claims it | See below |
| **Chat notification** (Slack or similar) | Does not exist; "Notify · Slack" appears only in a marketing mock | Post a summary and a link after a PR review. Summary only, never code or tokens |

A pull request channel is the natural home for this agent because it gives a real diff, a place to put line comments, and a trigger:

1. `POST /api/v1/review/webhook/github`: verify the `X-Hub-Signature-256` header, accept only `pull_request` opened and synchronize events, return 202 at once.
2. Queue a job keyed by repo, PR number and head SHA, so a redelivered webhook or a second push does not produce duplicate reviews. Cancel the running review when a new SHA arrives.
3. Fetch the PR diff through the API with an app installation token (no clone, no token in a command line).
4. Run the same graph. The diff gives exact file and line positions, which removes most of the `line_ref` problem.
5. Post one review with line comments for severe findings and a summary comment for the rest. Update the existing summary on later pushes instead of adding a new one.

All channels should call one function that builds the state and runs the graph, with the channel deciding only how input arrives and how output is shown.

---

## 5. Order of work

| # | Work | Why first |
|---|---|---|
| 1 | Commit the current working tree, pin `requirements.txt`, test once against the real model in a browser | Everything so far was tested only with fakes |
| 2 | Security: symlink check, URL allow-list and `--`, authentication, CORS | Must be closed before any public deploy |
| 3 | Quick correctness fixes: dedup on `"unknown"`, `/run` error status, CLI response fields, f-string comment, one default model and one env file | Small changes, real bugs |
| 4 | A test set: 15–20 files with known issues plus a few clean ones, scored for findings caught and false alarms | Needed to judge every later step |
| 5 | Model call: system message, `temperature: 0`, `max_tokens`, JSON mode, line-numbered code, call logging | Improves the single call before multiplying it |
| 6 | Reducers on the state, `prepare` and `review_batch` with `Send`, concurrency limit, partial results | The orchestration change itself |
| 7 | Evidence-based validation, new dedup key, verify call for severe findings | Quality, measured with the test set |
| 8 | Progress events, shared SSE helper, fixes and tests on demand | User-visible speed |
| 9 | Persistent checkpointer and job store; rewrite the CLI onto the backend protocol | Removes the single-worker limit |
| 10 | Pull request webhook, then chat notification | New channel on top of a stable graph |
| 11 | Delete dead code, update `architecture.md`, `multi-agent-architecture.md` and the marketing components | Keeps docs matching the code |

Steps 6 and 7 are only worth doing if repo and PR reviews matter. If the product is snippet review, steps 1–5 and 8 are enough and the graph can stay as it is.
