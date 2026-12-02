"""
workflow_engine/executor.py
===========================
Executes one claimed run.

Scheduling: a step is ready when every parent has succeeded (or failed with
on_error: continue). All ready steps start together, up to MAX_PARALLEL per
run, so independent branches run side by side and a join waits for both.

Per step: templates are resolved, the config is checked against the block's
schema, and run() is awaited with the step's timeout. Retryable errors are
tried again with exponential back-off, up to the step's attempts.

Conditions: an edge leaving a condition is live only if its exit (true/false)
matches the result. A step whose incoming edges are all dead is skipped, and
that carries down the branch; a join runs when at least one edge is live.

Failure: by default a failed step stops new steps from starting, lets running
ones finish, marks the rest skipped and fails the run. on_error: continue
lets the branch go on.

Secrets: the {{secrets.*}} a run uses are decrypted once at the start and
masked out of everything stored or shown (step input, output, errors, events).

Large outputs (over 256 KB) go to a JSON file; the step row keeps a preview.

A heartbeat renews the lease every RENEW_S and reads cancel_requested; on
cancel, a lost lease or the run timeout it cancels the running steps. A step
that runs in a thread (LLM calls) gets a threading.Event it must watch.

Crash recovery: steps already succeeded in step_runs are not run again; the
run continues from the first step without a result (see worker.py).
"""

import asyncio
import json
import logging
import threading
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from pydantic import ValidationError

from app import config
from app.core import crypto
from app.workflow_engine import store
from app.workflow_engine.registry import Block, BlockError, StepContext, get_block
from app.workflow_engine.schema import Definition, Edge, Node
from app.workflow_engine.templating import TemplateError, mask, resolve, secret_refs

logger = logging.getLogger(__name__)
step_log = logging.getLogger("workflow.steps")

MAX_PARALLEL = 4
MAX_OUTPUT_BYTES = 20_000_000
DONE = ("succeeded", "failed", "skipped", "cancelled")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _preview(output: Any) -> str:
    if isinstance(output, dict):
        if isinstance(output.get("text"), str):
            return output["text"][:140]
        if "status" in output and "body" in output:
            return f"HTTP {output['status']}"
        return ", ".join(list(output)[:6])
    return str(output)[:140]


def _validation_message(exc: ValidationError) -> str:
    parts = []
    for err in exc.errors()[:3]:
        field = ".".join(str(p) for p in err["loc"])
        parts.append(f"{field}: {err['msg'].removeprefix('Value error, ')}" if field else err["msg"])
    return "; ".join(parts)


class RunExecutor:
    def __init__(self, run_id: str, owner: str, *, lease_s: float = 30.0, renew_s: float = 2.0,
                 max_parallel: int = MAX_PARALLEL, run_timeout_s: Optional[float] = None):
        self.run_id = run_id
        self.owner = owner
        self.lease_s = lease_s
        self.renew_s = renew_s
        self.max_parallel = max_parallel
        self.run_timeout_s = run_timeout_s or config.WORKFLOW_RUN_TIMEOUT_S
        self.lost = False            # another worker owns the run now; write nothing more
        self.cancelled = False
        self.timed_out = False
        self.llm_calls = 0
        self.tasks: Dict[str, asyncio.Task] = {}
        self.step_cancels: Dict[str, threading.Event] = {}
        self.outputs: Dict[str, Any] = {}
        self.errors: Dict[str, str] = {}
        self.skipped: set = set()
        self.secrets: Dict[str, str] = {}

    # ------------------------------------------------------------------
    async def execute(self) -> str:
        """Run to the end. Returns the final status, or 'lost' if the lease was lost."""
        run = store.load_run(self.run_id)
        if run is None or run["status"] != "running" or run["lease_owner"] != self.owner:
            return "lost"
        self.run = run
        self.defn = Definition.model_validate(run["definition"])
        self.nodes: Dict[str, Node] = {n.id: n for n in self.defn.nodes}
        self.incoming: Dict[str, List[Edge]] = {n: [] for n in self.nodes}
        for e in self.defn.edges:
            if e.source in self.nodes and e.target in self.nodes:
                self.incoming[e.target].append(e)
        self.trigger_id = next(n.id for n in self.defn.nodes if (get_block(n.type) or Block).kind == "trigger")
        started = run["started_at"] or _now()

        state = self._load_state()
        secrets_error = self._load_secrets()
        heartbeat = asyncio.create_task(self._heartbeat(started))
        failure: Optional[Tuple[str, str]] = None
        try:
            failure = next(((nid, self.errors.get(nid, "failed")) for nid, st in state.items()
                            if st == "failed" and self.nodes[nid].on_error == "fail"), None)
            if secrets_error and not failure:
                failure = (self.trigger_id, secrets_error)
            while True:
                if not (failure or self.cancelled or self.timed_out or self.lost):
                    self._skip_dead_branches(state)
                    for nid in self._ready(state):
                        if len(self.tasks) >= self.max_parallel:
                            break
                        state[nid] = "running"
                        self.tasks[nid] = asyncio.create_task(self._run_step(self.nodes[nid]), name=nid)
                if not self.tasks:
                    break
                done, _ = await asyncio.wait(list(self.tasks.values()), return_when=asyncio.FIRST_COMPLETED)
                for task in done:
                    nid = task.get_name()
                    self.tasks.pop(nid, None)
                    if task.cancelled():
                        state[nid] = "cancelled"
                        continue
                    exc = task.exception()
                    if exc is not None:   # a bug in the executor itself, not a step failure
                        logger.error("Step %s of run %s crashed", nid, self.run_id, exc_info=exc)
                        state[nid], self.errors[nid] = "failed", f"Internal error: {exc}"
                        failure = failure or (nid, self.errors[nid])
                        continue
                    status, detail = task.result()
                    state[nid] = status
                    if status == "succeeded":
                        self.outputs[nid] = detail
                    elif status == "failed":
                        self.errors[nid] = detail
                        if self.nodes[nid].on_error == "fail":
                            failure = failure or (nid, detail)
                    elif status == "cancelled":
                        pass
        finally:
            heartbeat.cancel()
            for t in self.tasks.values():
                t.cancel()
            if self.tasks:
                await asyncio.gather(*self.tasks.values(), return_exceptions=True)

        if self.lost:
            logger.warning("Run %s: lease lost; another worker will finish it", self.run_id)
            return "lost"
        duration_ms = int((_now() - started).total_seconds() * 1000)
        if self.cancelled:
            self._close_pending(state, "cancelled")
            status = "cancelled"
            store.finish_run(self.run_id, self.owner, status, error="Cancelled.",
                             event_payload={"duration_ms": duration_ms})
        elif self.timed_out:
            self._close_pending(state, "cancelled")
            status = "failed"
            store.finish_run(self.run_id, self.owner, status,
                             error=f"The run took longer than {int(self.run_timeout_s)} s and was stopped.",
                             event_payload={"error": "timeout", "duration_ms": duration_ms})
        elif failure:
            self._close_pending(state, "skipped")
            nid, err = failure
            status = "failed"
            name = self.nodes[nid].name or nid
            store.finish_run(self.run_id, self.owner, status, error=f"{name}: {err}", error_node_id=nid,
                             event_payload={"node_id": nid, "error": err, "duration_ms": duration_ms})
        else:
            status = "succeeded"
            store.finish_run(self.run_id, self.owner, status, result=self._mask(self._result()),
                             event_payload={"duration_ms": duration_ms})
        self._notify(status, failure)
        logger.info("Run %s %s in %d ms", self.run_id, status, duration_ms)
        return status

    # ------------------------------------------------------------------
    def _load_state(self) -> Dict[str, str]:
        """Status per node, from step_runs (crash recovery, reused steps). Writes pending rows for the rest."""
        rows = store.load_steps(self.run_id, with_data=True)
        state: Dict[str, str] = {}
        missing: List[Node] = []
        for nid, node in self.nodes.items():
            row = rows.get(nid)
            if row is None:
                missing.append(node)
                state[nid] = "pending"
                continue
            st = row["status"]
            if st == "succeeded":
                self.outputs[nid] = row["output"]
            elif st == "failed":
                self.errors[nid] = row["error"] or "failed"
            if st in ("running", "cancelled", "skipped"):
                st = "pending"      # interrupted or never reached: run it now
            state[nid] = st
        for node in missing:
            store.save_step(self.run_id, node.id, node.type, status="pending")
        return state

    def _load_secrets(self) -> Optional[str]:
        """Decrypt the secrets this run's steps refer to. Returns an error message, or None."""
        names = sorted({n for node in self.defn.nodes for n in secret_refs(node.config)})
        if not names:
            return None
        if not crypto.is_configured():
            return "Secrets can't be read: SECRETS_ENCRYPTION_KEY isn't set on the server."
        stored = store.encrypted_secrets(self.run["workspace_id"], names)
        try:
            self.secrets = {k: crypto.decrypt(v) for k, v in stored.items()}
        except Exception:
            return "A secret couldn't be decrypted. Save it again in the workflow secrets."
        missing = [n for n in names if n not in self.secrets]
        return f"Missing secret: {', '.join(missing)}. Add it in the workflow secrets." if missing else None

    def _mask(self, value: Any) -> Any:
        return mask(value, self.secrets)

    def _edge(self, e: Edge, state: Dict[str, str]) -> str:
        """'wait', 'live' or 'dead' for one incoming edge."""
        st = state.get(e.source)
        src = self.nodes[e.source]
        if st == "succeeded":
            if src.type == "logic.condition":
                result = bool((self.outputs.get(e.source) or {}).get("result"))
                return "live" if e.source_handle == ("true" if result else "false") else "dead"
            return "live"
        if st == "failed":
            if src.on_error == "continue":
                return "dead" if src.type == "logic.condition" else "live"
            return "wait"          # the run is failing; this step never starts
        if st in ("skipped", "cancelled"):
            return "dead"
        return "wait"

    def _ready(self, state: Dict[str, str]) -> List[str]:
        ready = []
        for nid, st in state.items():
            if st != "pending":
                continue
            edges = [self._edge(e, state) for e in self.incoming[nid]]
            if not edges or ("wait" not in edges and "live" in edges):
                ready.append(nid)
        return ready

    def _skip_dead_branches(self, state: Dict[str, str]) -> None:
        """Skip pending steps whose every incoming edge is dead, until nothing changes."""
        changed = True
        while changed:
            changed = False
            for nid, st in state.items():
                edges = [self._edge(e, state) for e in self.incoming[nid]]
                if st == "pending" and edges and all(x == "dead" for x in edges):
                    state[nid] = "skipped"
                    self.skipped.add(nid)
                    store.save_step(self.run_id, nid, self.nodes[nid].type, status="skipped", finished_at=_now(),
                                    event=("step.skipped", {"reason": "branch"}))
                    changed = True

    def _scope(self) -> Dict[str, Any]:
        steps = {nid: {"output": out} for nid, out in self.outputs.items()}
        for nid, err in self.errors.items():
            steps.setdefault(nid, {"output": None, "error": err})
        for nid in self.skipped:
            steps.setdefault(nid, {"output": None, "status": "skipped"})
        return {
            "trigger": self.outputs.get(self.trigger_id),
            "steps": steps,
            "secrets": self.secrets,
            "run": {"id": self.run_id, "workflow_id": self.run["workflow_id"], "version": self.run["version"],
                    "started_at": (self.run["started_at"] or _now()).isoformat()},
        }

    def _use_llm_call(self) -> None:
        self.llm_calls += 1
        if self.llm_calls > config.WORKFLOW_MAX_LLM_CALLS_PER_RUN:
            raise BlockError(f"This run used its {config.WORKFLOW_MAX_LLM_CALLS_PER_RUN} AI calls.")

    def _close_pending(self, state: Dict[str, str], status: str) -> None:
        for nid, st in state.items():
            if st == "pending":
                state[nid] = status
                store.save_step(self.run_id, nid, self.nodes[nid].type, status=status,
                                event=(f"step.{status}", {"reason": "stopped"}))

    def _result(self) -> Dict[str, Any]:
        """The values of the display steps, or of the last steps when there are none."""
        children = self.defn.children()
        displays = [n for n in self.defn.nodes if n.type == "output.display" and n.id in self.outputs]
        picked = displays or [n for n in self.defn.nodes if not children[n.id] and n.id in self.outputs]
        out = []
        for n in picked:
            o = self.outputs[n.id]
            if n.type == "output.display" and isinstance(o, dict):
                out.append({"node_id": n.id, "name": n.name, "label": o.get("label"), "value": o.get("value"),
                            "format": o.get("format", "markdown")})
            else:
                out.append({"node_id": n.id, "name": n.name, "label": n.name, "value": o, "format": "json"})
        return {"outputs": out}

    def _notify(self, status: str, failure: Optional[Tuple[str, str]]) -> None:
        if self.run["version"] is None or status == "cancelled":
            return   # test runs from the editor don't notify
        try:
            from app.core.schema import workflows
            from app.core.db import transaction
            from sqlalchemy import select
            from app.notifications import service
            with transaction() as conn:
                name = conn.execute(select(workflows.c.name).where(
                    workflows.c.id == self.run["workflow_id"])).scalar_one_or_none() or "Workflow"
            detail = "" if status == "succeeded" else (failure[1] if failure else "")
            service.workflow_run_finished(
                self.run["workspace_id"], name, status == "succeeded", detail[:300],
                url=service._app_url(f"/modules/workflow-automation?workflow={self.run['workflow_id']}"
                                     f"&run={self.run_id}"))
        except Exception:
            logger.exception("Could not send the workflow notification for run %s", self.run_id)

    # ------------------------------------------------------------------
    async def _heartbeat(self, started: datetime) -> None:
        while True:
            await asyncio.sleep(self.renew_s)
            try:
                ours, cancel = store.renew_lease(self.run_id, self.owner, self.lease_s)
            except Exception:
                logger.exception("Run %s: lease renewal failed", self.run_id)
                continue
            if not ours:
                self.lost = True
            elif cancel:
                self.cancelled = True
            elif (_now() - started).total_seconds() > self.run_timeout_s:
                self.timed_out = True
            if self.lost or self.cancelled or self.timed_out:
                for ev in self.step_cancels.values():
                    ev.set()
                for t in list(self.tasks.values()):
                    t.cancel()
                return

    async def _run_step(self, node: Node) -> Tuple[str, Any]:
        block = get_block(node.type)
        assert block is not None
        attempts = node.retry.max_attempts if node.retry else block.default_attempts
        backoff = node.retry.backoff_s if node.retry else 2.0
        timeout = node.timeout_s or block.default_timeout_s
        resolved: Any = None
        err: BlockError = BlockError("not run")

        for attempt in range(1, attempts + 1):
            cancel = threading.Event()
            self.step_cancels[node.id] = cancel
            t0 = time.monotonic()
            store.save_step(self.run_id, node.id, node.type, status="running", attempt=attempt, error=None,
                            started_at=_now(), finished_at=None, event=("step.started", {"attempt": attempt}))
            ctx = StepContext(run_id=self.run_id, workflow_id=self.run["workflow_id"],
                              workspace_id=self.run["workspace_id"], node_id=node.id, attempt=attempt,
                              run_input=self.run["input"] or {}, cancel=cancel, use_llm_call=self._use_llm_call)
            try:
                resolved = resolve(block.with_defaults(node.config), self._scope())
                cfg = block.Config.model_validate(resolved)
                output = await asyncio.wait_for(block.run(ctx, cfg), timeout)
                output = json.loads(json.dumps(output, default=str))
                shown = self._mask(output)
                data = json.dumps(shown, ensure_ascii=False).encode()
                if len(data) > MAX_OUTPUT_BYTES:
                    raise BlockError("The step's output is larger than 20 MB.")
                stored, path = shown, None
                if len(data) > store.BLOB_THRESHOLD_BYTES:
                    path = await asyncio.to_thread(store.save_blob, self.run_id, node.id, data)
                    stored = store.blob_preview(shown)
                ms = int((time.monotonic() - t0) * 1000)
                store.save_step(self.run_id, node.id, node.type, status="succeeded", input=self._mask(resolved),
                                output=stored, output_path=path, output_size=len(data), meta=ctx.meta,
                                finished_at=_now(), duration_ms=ms,
                                event=("step.succeeded", {"attempt": attempt, "duration_ms": ms,
                                                          "preview": _preview(shown)}))
                self._log(node, "succeeded", attempt, ms, ctx.meta)
                return "succeeded", output
            except asyncio.CancelledError:
                cancel.set()
                if not self.lost:
                    store.save_step(self.run_id, node.id, node.type, status="cancelled", finished_at=_now(),
                                    duration_ms=int((time.monotonic() - t0) * 1000), meta=ctx.meta,
                                    event=("step.cancelled", {"attempt": attempt}))
                raise
            except asyncio.TimeoutError:
                cancel.set()
                err = BlockError(f"Timed out after {timeout} s.", retryable=True)
            except BlockError as exc:
                err = exc
            except TemplateError as exc:
                err = BlockError(str(exc))
            except ValidationError as exc:
                err = BlockError(_validation_message(exc))
            except Exception as exc:
                logger.exception("Step %s of run %s raised", node.id, self.run_id)
                err = BlockError(f"Unexpected error: {exc}")

            ms = int((time.monotonic() - t0) * 1000)
            will_retry = err.retryable and attempt < attempts and not (self.cancelled or self.lost)
            err = BlockError(self._mask(str(err)), err.retryable)
            store.save_step(self.run_id, node.id, node.type, status="running" if will_retry else "failed",
                            input=self._mask(resolved) if isinstance(resolved, dict) else None, error=str(err),
                            meta=ctx.meta, finished_at=None if will_retry else _now(), duration_ms=ms,
                            event=("step.failed", {"attempt": attempt, "error": str(err), "will_retry": will_retry,
                                                   "duration_ms": ms}))
            self._log(node, "failed", attempt, ms, ctx.meta, str(err))
            if not will_retry:
                return "failed", str(err)
            await asyncio.sleep(backoff * (2 ** (attempt - 1)))
        return "failed", str(err)

    def _log(self, node: Node, status: str, attempt: int, ms: int, meta: Dict[str, Any], error: str = "") -> None:
        step_log.info(json.dumps({
            "run_id": self.run_id, "workflow_id": self.run["workflow_id"], "node_id": node.id, "block": node.type,
            "status": status, "attempt": attempt, "duration_ms": ms, "error": error[:200] or None,
            **{k: meta[k] for k in ("provider", "model", "input_tokens", "output_tokens") if k in meta},
        }))
