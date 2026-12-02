"""
routers/workflows.py
====================
Workflow engine API. Everything is scoped to the caller's workspace; viewers
can read, editors can change and run.

    GET    /api/py/workflow-blocks                         block catalog (types, config schemas, presets)

    POST   /api/py/workflows                               create
    GET    /api/py/workflows                               list (?status=&q=)
    GET    /api/py/workflows/{id}                          one, with its draft definition
    PUT    /api/py/workflows/{id}                          save the draft (409 if someone saved since)
    DELETE /api/py/workflows/{id}                          archive (409 while a run is active)
    POST   /api/py/workflows/{id}/validate                 check the draft, or a definition in the body
    POST   /api/py/workflows/{id}/publish                  freeze the draft as a new version (422 if invalid)
    GET    /api/py/workflows/{id}/versions                 version history
    GET    /api/py/workflows/{id}/versions/{n}             one version's definition

    POST   /api/py/workflows/{id}/runs                     start a run -> 202 {run_id}
    GET    /api/py/workflows/{id}/runs                     run history (?status=&cursor=&limit=)
    GET    /api/py/workflow-runs/{run_id}                  run with all steps
    GET    /api/py/workflow-runs/{run_id}/steps/{node_id}  one step's input and output
    GET    /api/py/workflow-runs/{run_id}/events           live events (SSE, honours Last-Event-ID)
    POST   /api/py/workflow-runs/{run_id}/cancel           request cancel
    POST   /api/py/workflow-runs/{run_id}/retry            new run that reuses the succeeded steps

    GET    /api/py/workflow-runs/{run_id}/steps/{node_id}/output  a large step output as a JSON file

    POST   /api/py/workflow-files                          upload a file for a file trigger
    GET    /api/py/workflow-files/{file_id}                download it (also exported PDFs)

    GET    /api/py/workflow-secrets                        secret names (never values) and where they're used
    PUT    /api/py/workflow-secrets/{name}                 set or replace (editor)
    DELETE /api/py/workflow-secrets/{name}                 remove (409 while used, unless ?force=true)

    GET    /api/py/workflows/{id}/hook                     webhook status
    POST   /api/py/workflows/{id}/hook                     create or rotate the webhook URL (shown once)
    DELETE /api/py/workflows/{id}/hook                     turn the webhook off
    POST   /api/py/workflow-hooks/{token}                  PUBLIC: start the published version -> 202 {run_id}

    GET    /api/py/workflows/{id}/schedule                 schedule status and the next times
    PUT    /api/py/workflows/{id}/schedule                 pause or resume {enabled}

    GET    /api/py/workflow-tables                         the workspace's tables
    GET    /api/py/workflow-tables/{name}/rows             rows, newest first
    DELETE /api/py/workflow-tables/{name}                  delete a table (editor)
    DELETE /api/py/workflow-tables/{name}/rows/{row_id}    delete a row (editor)

Validation failures answer 422 with detail = {"message", "errors": [{node_id, field, message}]}
so the canvas can mark the steps.
"""

import asyncio
import hashlib
import hmac
import json
import os
import secrets as pysecrets
import threading
import time
from collections import deque
from datetime import datetime, timezone
from typing import Any, Deque, Dict, List, Literal, Optional, Union

from fastapi import APIRouter, Depends, File, Header, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field

from app import config
from app.core import crypto
from app.core.auth import AuthContext, audit, require_role
from app.workflow_engine import cron, store, validator, worker
from app.workflow_engine.events import hub
from app.workflow_engine.templating import SECRET_NAME
from app.workflow_engine.registry import catalog, get_block
from app.workflow_engine.schema import EMPTY_DEFINITION, MAX_DEFINITION_BYTES, Definition

router = APIRouter(prefix="/api/py", tags=["Workflows"])

MAX_FILE_BYTES = 20 * 1024 * 1024
FILE_TYPES = {".pdf": "application/pdf", ".txt": "text/plain", ".md": "text/markdown", ".csv": "text/csv",
              ".json": "application/json",
              ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}
SSE_MAX_S = 30 * 60
SSE_KEEPALIVE_S = 15.0
HOOK_MAX_BODY = 256 * 1024
HOOK_RATE_PER_MIN = 60


def _iso(v: Optional[datetime]) -> Optional[str]:
    return v.isoformat() if v else None


def _invalid(message: str, errors: List[Dict[str, Any]], status: int = 422) -> HTTPException:
    return HTTPException(status_code=status, detail={"message": message, "errors": errors})


def _workflow_out(row: Dict[str, Any], ctx: AuthContext, full: bool = False) -> Dict[str, Any]:
    out = {
        "id": str(row["id"]), "name": row["name"], "description": row["description"], "status": row["status"],
        "published_version": row["published_version"], "created_at": _iso(row["created_at"]),
        "updated_at": _iso(row["updated_at"]), "can_edit": ctx.has_role("editor"),
    }
    if "node_count" in row:
        out.update(node_count=row["node_count"], last_run_status=row.get("last_run_status"),
                   last_run_at=_iso(row.get("last_run_at")))
    if full:
        out["definition"] = row["draft_definition"]
    return out


def _get_workflow_or_404(ctx: AuthContext, workflow_id: str) -> Dict[str, Any]:
    wf = store.get_workflow(ctx.workspace_id, workflow_id)
    if wf is None or wf["status"] == "archived":
        raise HTTPException(status_code=404, detail="Workflow not found.")
    return wf


def _check_definition_shape(definition: Dict[str, Any]) -> Dict[str, Any]:
    """Drafts may be incomplete, but must be the right shape: it is what the engine will read."""
    if len(json.dumps(definition)) > MAX_DEFINITION_BYTES:
        raise HTTPException(status_code=413, detail="The workflow is too large to save (512 KB at most).")
    defn, issues = validator.parse(definition)
    if defn is None:
        raise _invalid("The workflow couldn't be saved.", issues)
    return defn.model_dump(mode="json", exclude_none=True)


# ---------------------------------------------------------------------------
# Catalog
# ---------------------------------------------------------------------------

@router.get("/workflow-blocks")
def list_blocks(ctx: AuthContext = Depends(require_role("viewer"))) -> List[Dict[str, Any]]:
    return catalog()


# ---------------------------------------------------------------------------
# Workflows
# ---------------------------------------------------------------------------

class CreateWorkflow(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=2000)
    definition: Optional[Dict[str, Any]] = None


@router.post("/workflows", status_code=201)
def create_workflow(req: CreateWorkflow, ctx: AuthContext = Depends(require_role("editor"))) -> Dict[str, Any]:
    definition = _check_definition_shape(req.definition or EMPTY_DEFINITION)
    row = store.create_workflow(ctx.workspace_id, ctx.user_id, req.name.strip(), req.description.strip(), definition)
    audit(ctx, "workflow.create", "workflow", row["id"], {"name": row["name"]})
    return _workflow_out(row, ctx, full=True)


@router.get("/workflows")
def list_workflows(status: Optional[Literal["draft", "active", "archived"]] = None, q: Optional[str] = None,
                   ctx: AuthContext = Depends(require_role("viewer"))) -> Dict[str, Any]:
    rows = store.list_workflows(ctx.workspace_id, status, (q or "").strip()[:100] or None)
    return {"items": [_workflow_out(r, ctx) for r in rows], "can_edit": ctx.has_role("editor")}


@router.get("/workflows/{workflow_id}")
def get_workflow(workflow_id: str, ctx: AuthContext = Depends(require_role("viewer"))) -> Dict[str, Any]:
    return _workflow_out(_get_workflow_or_404(ctx, workflow_id), ctx, full=True)


class SaveWorkflow(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    description: Optional[str] = Field(default=None, max_length=2000)
    definition: Optional[Dict[str, Any]] = None
    updated_at: Optional[datetime] = None     # the version you loaded; omit to overwrite


@router.put("/workflows/{workflow_id}")
def save_workflow(workflow_id: str, req: SaveWorkflow,
                  ctx: AuthContext = Depends(require_role("editor"))) -> Dict[str, Any]:
    values: Dict[str, Any] = {}
    if req.name is not None:
        values["name"] = req.name.strip()
    if req.description is not None:
        values["description"] = req.description.strip()
    if req.definition is not None:
        values["draft_definition"] = _check_definition_shape(req.definition)
    result, row = store.update_draft(ctx.workspace_id, workflow_id, values, req.updated_at)
    if result == "missing":
        raise HTTPException(status_code=404, detail="Workflow not found.")
    if result == "conflict":
        raise HTTPException(status_code=409, detail="Someone else saved this workflow after you opened it. "
                                                    "Reload to see their changes.")
    return _workflow_out(row, ctx, full=True)


@router.delete("/workflows/{workflow_id}")
def archive_workflow(workflow_id: str, ctx: AuthContext = Depends(require_role("editor"))) -> Dict[str, Any]:
    result = store.archive_workflow(ctx.workspace_id, workflow_id)
    if result == "missing":
        raise HTTPException(status_code=404, detail="Workflow not found.")
    if result == "active_runs":
        raise HTTPException(status_code=409, detail="A run of this workflow is still going. Cancel it first.")
    audit(ctx, "workflow.archive", "workflow", workflow_id)
    return {"status": "archived", "id": workflow_id}


class ValidateRequest(BaseModel):
    definition: Optional[Dict[str, Any]] = None


@router.post("/workflows/{workflow_id}/validate")
def validate_workflow(workflow_id: str, req: Optional[ValidateRequest] = None,
                      ctx: AuthContext = Depends(require_role("viewer"))) -> Dict[str, Any]:
    wf = _get_workflow_or_404(ctx, workflow_id)
    definition = req.definition if req and req.definition is not None else wf["draft_definition"]
    errors = validator.validate(definition, store.secret_names(ctx.workspace_id))
    return {"valid": not errors, "errors": errors}


@router.post("/workflows/{workflow_id}/publish")
def publish_workflow(workflow_id: str, ctx: AuthContext = Depends(require_role("editor"))) -> Dict[str, Any]:
    wf = _get_workflow_or_404(ctx, workflow_id)
    errors = validator.validate(wf["draft_definition"], store.secret_names(ctx.workspace_id))
    if errors:
        raise _invalid("Fix these problems before publishing.", errors)
    version, created = store.publish(ctx.workspace_id, workflow_id, wf["draft_definition"], ctx.user_id)
    if created:
        audit(ctx, "workflow.publish", "workflow", workflow_id, {"version": version})
    return {"version": version, "created": created}


@router.get("/workflows/{workflow_id}/versions")
def list_versions(workflow_id: str, ctx: AuthContext = Depends(require_role("viewer"))) -> List[Dict[str, Any]]:
    _get_workflow_or_404(ctx, workflow_id)
    return [{"version": v["version"], "created_at": _iso(v["created_at"]), "created_by": v["created_by"]}
            for v in store.list_versions(workflow_id)]


@router.get("/workflows/{workflow_id}/versions/{version}")
def get_version(workflow_id: str, version: int, ctx: AuthContext = Depends(require_role("viewer"))) -> Dict[str, Any]:
    _get_workflow_or_404(ctx, workflow_id)
    v = store.get_version(workflow_id, version)
    if v is None:
        raise HTTPException(status_code=404, detail="Version not found.")
    return {"version": v["version"], "definition": v["definition"], "created_at": _iso(v["created_at"])}


# ---------------------------------------------------------------------------
# Runs
# ---------------------------------------------------------------------------

class StartRun(BaseModel):
    input: Dict[str, Any] = Field(default_factory=dict)
    version: Union[Literal["draft"], int, None] = None    # default: the published version
    from_node: Optional[str] = None                       # run from this step, reusing earlier results
    reuse_run_id: Optional[str] = None                    # ...of this run


def _reusable_steps(old_run: Dict[str, Any], defn: Definition, from_node: Optional[str]) -> Dict[str, Dict[str, Any]]:
    """Succeeded steps of old_run that can stand in for this run's: same block, same config, every
    parent reused too, and not from_node or anything after it."""
    old_defn = Definition.model_validate(old_run["definition"])
    old_steps = store.load_steps(str(old_run["id"]), with_data=True)
    blocked = ({from_node} | defn.descendants(from_node)) if from_node else set()
    parents = defn.parents()
    reuse: Dict[str, Dict[str, Any]] = {}
    changed = True
    while changed:                    # parents first; the graph is small
        changed = False
        for node in defn.nodes:
            if node.id in reuse or node.id in blocked:
                continue
            old_node, step = old_defn.node(node.id), old_steps.get(node.id)
            if (old_node is None or step is None or step["status"] != "succeeded"
                    or old_node.type != node.type or old_node.config != node.config):
                continue
            if all(p in reuse for p in parents[node.id]):
                reuse[node.id] = step
                changed = True
    return reuse


def _queue_run(*, workspace_id: str, user_id: Optional[str], wf: Dict[str, Any], definition: Dict[str, Any],
               version: Optional[int], run_input: Dict[str, Any], source: str,
               reuse: Optional[Dict[str, Dict[str, Any]]] = None, reused_from: Optional[str] = None,
               from_node: Optional[str] = None, idempotency_key: Optional[str] = None,
               ctx: Optional[AuthContext] = None) -> Dict[str, Any]:
    reuse = reuse or {}
    defn = Definition.model_validate(definition)
    trigger = next(n for n in defn.nodes if get_block(n.type).kind == "trigger")
    if trigger.id not in reuse:
        block = get_block(trigger.type)
        problems = block.validate_input(block.Config.model_validate(trigger.config), run_input, workspace_id)
        if problems:
            raise _invalid("The run's input isn't valid.",
                           [{"node_id": trigger.id, "field": "input", "message": p} for p in problems])
    active, today = store.run_counts(workspace_id)
    if active >= config.WORKFLOW_MAX_ACTIVE_RUNS:
        raise HTTPException(status_code=429, detail=f"This workspace already has {active} runs going. "
                                                    "Wait for one to finish.")
    if today >= config.WORKFLOW_MAX_RUNS_PER_DAY:
        raise HTTPException(status_code=429, detail="This workspace reached its daily run limit.")
    run, created = store.create_run(
        workspace_id=workspace_id, workflow_id=str(wf["id"]), user_id=user_id, version=version,
        definition=definition, trigger_type=trigger.type, run_input=run_input, source=source, reuse=reuse,
        reused_from=reused_from, from_node=from_node, idempotency_key=idempotency_key)
    if created:
        if ctx is not None:
            audit(ctx, "workflow.run", "workflow_run", run["id"],
                  {"workflow_id": str(wf["id"]), "version": version, "reused": len(reuse), "source": source})
        worker.wake()
    return {"run_id": str(run["id"]), "status": run["status"], "created": created}


@router.post("/workflows/{workflow_id}/runs", status_code=202)
def start_run(workflow_id: str, req: StartRun, idempotency_key: Optional[str] = Header(default=None, max_length=200),
              ctx: AuthContext = Depends(require_role("editor"))) -> Dict[str, Any]:
    wf = _get_workflow_or_404(ctx, workflow_id)
    if idempotency_key:
        existing = store.find_by_idempotency_key(workflow_id, idempotency_key)
        if existing:
            return {"run_id": str(existing["id"]), "status": existing["status"], "created": False}

    if req.version == "draft":
        definition, version = wf["draft_definition"], None
        errors = validator.validate(definition, store.secret_names(ctx.workspace_id))
        if errors:
            raise _invalid("Fix these problems before running.", errors)
    else:
        version = req.version if req.version is not None else wf["published_version"]
        if version is None:
            raise HTTPException(status_code=409, detail="This workflow isn't published yet. Publish it, "
                                                        "or run the draft.")
        v = store.get_version(workflow_id, version)
        if v is None:
            raise HTTPException(status_code=404, detail="Version not found.")
        definition = v["definition"]

        # A block may have been removed or switched off, or a secret deleted, since publishing
        errors = validator.validate(definition, store.secret_names(ctx.workspace_id))
        if errors:
            raise _invalid(f"Version {version} can't run anymore. Publish a new version.", errors)

    defn = Definition.model_validate(definition)
    reuse: Dict[str, Dict[str, Any]] = {}
    run_input = req.input
    if req.from_node and not req.reuse_run_id:
        raise HTTPException(status_code=422, detail="from_node needs reuse_run_id: the run whose results to reuse.")
    if req.from_node and defn.node(req.from_node) is None:
        raise HTTPException(status_code=422, detail=f"There's no step '{req.from_node}' in this workflow.")
    if req.reuse_run_id:
        old = store.get_run(ctx.workspace_id, req.reuse_run_id)
        if old is None or str(old["workflow_id"]) != workflow_id:
            raise HTTPException(status_code=404, detail="The run to reuse wasn't found.")
        reuse = _reusable_steps(old, defn, req.from_node)
        if not run_input:
            run_input = old["input"] or {}
    return _queue_run(workspace_id=ctx.workspace_id, user_id=ctx.user_id, wf=wf, definition=definition,
                      version=version, run_input=run_input, source="editor" if version is None else "api",
                      reuse=reuse, reused_from=req.reuse_run_id if reuse else None, from_node=req.from_node,
                      idempotency_key=idempotency_key, ctx=ctx)


@router.get("/workflows/{workflow_id}/runs")
def list_runs(workflow_id: str, status: Optional[str] = None, cursor: Optional[datetime] = None,
              limit: int = Query(default=20, ge=1, le=100),
              ctx: AuthContext = Depends(require_role("viewer"))) -> Dict[str, Any]:
    _get_workflow_or_404(ctx, workflow_id)
    rows = store.list_runs(workflow_id, status, cursor, limit + 1)
    items = [{"id": str(r["id"]), "status": r["status"], "version": r["version"], "trigger_type": r["trigger_type"],
              "source": r["source"], "user_id": r["user_id"], "error": r["error"], "error_node_id": r["error_node_id"],
              "created_at": _iso(r["created_at"]), "started_at": _iso(r["started_at"]),
              "finished_at": _iso(r["finished_at"])} for r in rows[:limit]]
    return {"items": items, "next_cursor": items[-1]["created_at"] if len(rows) > limit else None}


@router.get("/workflow-runs")
def list_workspace_runs(status: Optional[List[Literal["queued", "running", "succeeded", "failed", "cancelled"]]] = Query(None),
                        limit: int = Query(default=20, ge=1, le=100),
                        ctx: AuthContext = Depends(require_role("viewer"))) -> Dict[str, Any]:
    """Newest runs across every workflow in the workspace (for the home dashboard)."""
    rows = store.list_workspace_runs(ctx.workspace_id, status, limit)
    return {"items": [{"id": str(r["id"]), "workflow_id": str(r["workflow_id"]), "workflow_name": r["workflow_name"],
                       "status": r["status"], "version": r["version"], "trigger_type": r["trigger_type"],
                       "source": r["source"], "error": r["error"], "error_node_id": r["error_node_id"],
                       "created_at": _iso(r["created_at"]), "started_at": _iso(r["started_at"]),
                       "finished_at": _iso(r["finished_at"])} for r in rows]}


def _get_run_or_404(ctx: AuthContext, run_id: str) -> Dict[str, Any]:
    run = store.get_run(ctx.workspace_id, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found.")
    return run


def _step_out(s: Dict[str, Any]) -> Dict[str, Any]:
    return {"node_id": s["node_id"], "block_type": s["block_type"], "status": s["status"], "attempt": s["attempt"],
            "error": s["error"], "meta": s["meta"], "reused": s["reused"], "started_at": _iso(s["started_at"]),
            "finished_at": _iso(s["finished_at"]), "duration_ms": s["duration_ms"]}


@router.get("/workflow-runs/{run_id}")
def get_run(run_id: str, ctx: AuthContext = Depends(require_role("viewer"))) -> Dict[str, Any]:
    run = _get_run_or_404(ctx, run_id)
    steps = store.load_steps(run_id)
    order = [n["id"] for n in run["definition"].get("nodes", [])]
    return {
        "id": str(run["id"]), "workflow_id": str(run["workflow_id"]), "status": run["status"],
        "version": run["version"], "trigger_type": run["trigger_type"], "source": run["source"],
        "input": run["input"],
        "result": run["result"], "error": run["error"], "error_node_id": run["error_node_id"],
        "from_node": run["from_node"], "reused_from_run_id": run["reused_from_run_id"],
        "cancel_requested": run["cancel_requested"], "definition": run["definition"],
        "created_at": _iso(run["created_at"]), "started_at": _iso(run["started_at"]),
        "finished_at": _iso(run["finished_at"]), "last_event_id": run["event_seq"],
        "steps": [_step_out(steps[n]) for n in order if n in steps],
    }


@router.get("/workflow-runs/{run_id}/steps/{node_id}")
def get_step(run_id: str, node_id: str, ctx: AuthContext = Depends(require_role("viewer"))) -> Dict[str, Any]:
    _get_run_or_404(ctx, run_id)
    step = store.get_step(run_id, node_id)
    if step is None:
        raise HTTPException(status_code=404, detail="Step not found.")
    large = bool(step["output_path"])
    return {**_step_out(step), "input": step["input"], "output": step["output"], "output_truncated": large,
            "output_size": step["output_size"]}


@router.get("/workflow-runs/{run_id}/steps/{node_id}/output")
def get_step_output(run_id: str, node_id: str, ctx: AuthContext = Depends(require_role("viewer"))) -> Any:
    """The full output of a step. Large outputs come from their JSON file."""
    _get_run_or_404(ctx, run_id)
    step = store.get_step(run_id, node_id)
    if step is None:
        raise HTTPException(status_code=404, detail="Step not found.")
    if step["output_path"]:
        path = (store.files_dir() / step["output_path"]).resolve()
        if store.files_dir().resolve() not in path.parents or not path.exists():
            raise HTTPException(status_code=410, detail="This output was removed after the retention period.")
        return FileResponse(path, media_type="application/json", filename=f"{node_id}-output.json")
    return step["output"]


@router.get("/workflow-runs/{run_id}/events")
async def run_events(run_id: str, request: Request, after: int = Query(default=0, ge=0),
                     last_event_id: Optional[str] = Header(default=None),
                     ctx: AuthContext = Depends(require_role("viewer"))) -> StreamingResponse:
    await asyncio.to_thread(_get_run_or_404, ctx, run_id)
    start = after
    if last_event_id and last_event_id.isdigit():
        start = max(start, int(last_event_id))

    async def stream():
        seq = start
        started = time.monotonic()
        last_sent = time.monotonic()
        sub = hub.subscribe(run_id)           # before the first read: no event can slip between
        try:
            yield "retry: 2000\n\n"
            while time.monotonic() - started < SSE_MAX_S:
                if await request.is_disconnected():
                    return
                sub.clear()
                events = await asyncio.to_thread(store.events_after, run_id, seq)
                for ev in events:
                    seq = ev["seq"]
                    data = {"seq": ev["seq"], "node_id": ev["node_id"], "at": _iso(ev["created_at"]), **ev["payload"]}
                    yield f"id: {ev['seq']}\nevent: {ev['type']}\ndata: {json.dumps(data)}\n\n"
                    last_sent = time.monotonic()
                    if ev["type"] in store.FINAL_EVENTS:
                        return
                if events:
                    continue
                # Woken by pg_notify when the run gets an event; the timeout also checks for a
                # closed connection and sends keep-alives
                await sub.wait(timeout=5.0)
                if time.monotonic() - last_sent >= SSE_KEEPALIVE_S:
                    last_sent = time.monotonic()
                    yield ": keep-alive\n\n"
        finally:
            sub.close()

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.post("/workflow-runs/{run_id}/cancel", status_code=202)
def cancel_run(run_id: str, ctx: AuthContext = Depends(require_role("editor"))) -> Dict[str, Any]:
    result = store.request_cancel(ctx.workspace_id, run_id)
    if result == "missing":
        raise HTTPException(status_code=404, detail="Run not found.")
    if result == "finished":
        raise HTTPException(status_code=409, detail="This run has already finished.")
    audit(ctx, "workflow_run.cancel", "workflow_run", run_id)
    return {"status": "cancelled" if result == "cancelled" else "cancel_requested"}


@router.post("/workflow-runs/{run_id}/retry", status_code=202)
def retry_run(run_id: str, ctx: AuthContext = Depends(require_role("editor"))) -> Dict[str, Any]:
    old = _get_run_or_404(ctx, run_id)
    if old["status"] not in ("failed", "cancelled"):
        raise HTTPException(status_code=409, detail="Only failed or cancelled runs can be retried.")
    wf = _get_workflow_or_404(ctx, str(old["workflow_id"]))
    errors = validator.validate(old["definition"], store.secret_names(ctx.workspace_id))
    if errors:
        raise _invalid("This run's workflow can't run anymore. Start a new run.", errors)
    defn = Definition.model_validate(old["definition"])
    reuse = _reusable_steps(old, defn, None)
    return _queue_run(workspace_id=ctx.workspace_id, user_id=ctx.user_id, wf=wf, definition=old["definition"],
                      version=old["version"], run_input=old["input"] or {}, source="retry", reuse=reuse,
                      reused_from=run_id, ctx=ctx)


# ---------------------------------------------------------------------------
# Files
# ---------------------------------------------------------------------------

@router.post("/workflow-files", status_code=201)
async def upload_file(file: UploadFile = File(...), ctx: AuthContext = Depends(require_role("editor"))) -> Dict[str, Any]:
    name = os.path.basename(file.filename or "").strip() or "upload"
    ext = os.path.splitext(name)[1].lower()
    if ext not in FILE_TYPES:
        raise HTTPException(status_code=400, detail=f"Upload a {', '.join(sorted(FILE_TYPES))} file.")
    data = await file.read(MAX_FILE_BYTES + 1)
    if len(data) > MAX_FILE_BYTES:
        raise HTTPException(status_code=413, detail="Files can be 20 MB at most.")
    if not data:
        raise HTTPException(status_code=400, detail="The file is empty.")
    row = await asyncio.to_thread(store.save_file, ctx.workspace_id, ctx.user_id, name[:200], FILE_TYPES[ext], data)
    return {"file_id": str(row["id"]), "name": row["name"], "size": row["size"], "mime": row["mime"]}


@router.get("/workflow-files/{file_id}")
def download_file(file_id: str, ctx: AuthContext = Depends(require_role("viewer"))) -> FileResponse:
    row = store.get_file(ctx.workspace_id, file_id)
    if row is None:
        raise HTTPException(status_code=404, detail="File not found.")
    return FileResponse(store.file_path(row), media_type=row["mime"], filename=row["name"])


# ---------------------------------------------------------------------------
# Secrets
# ---------------------------------------------------------------------------

def _require_crypto() -> None:
    if not crypto.is_configured():
        raise HTTPException(status_code=503, detail="Secrets aren't set up on the server: SECRETS_ENCRYPTION_KEY "
                                                    "is missing. See docs/setup.md.")


@router.get("/workflow-secrets")
def list_secrets(ctx: AuthContext = Depends(require_role("viewer"))) -> Dict[str, Any]:
    items = [{"name": r["name"], "created_by": r["created_by"], "updated_at": _iso(r["updated_at"]),
              "used_by": store.workflows_using_secret(ctx.workspace_id, r["name"])}
             for r in store.list_secrets(ctx.workspace_id)]
    return {"configured": crypto.is_configured(), "can_edit": ctx.has_role("editor"), "items": items}


class SecretValue(BaseModel):
    value: str = Field(min_length=1, max_length=10_000)


def _check_secret_name(name: str) -> None:
    if not SECRET_NAME.match(name):
        raise HTTPException(status_code=400, detail="Secret names use capital letters, digits and _, "
                                                    "starting with a letter, e.g. API_TOKEN.")


@router.put("/workflow-secrets/{name}")
def put_secret(name: str, req: SecretValue, ctx: AuthContext = Depends(require_role("editor"))) -> Dict[str, Any]:
    _check_secret_name(name)
    _require_crypto()
    if len(store.list_secrets(ctx.workspace_id)) >= 100 and name not in store.secret_names(ctx.workspace_id):
        raise HTTPException(status_code=400, detail="A workspace can have 100 secrets at most.")
    created = store.put_secret(ctx.workspace_id, name, crypto.encrypt(req.value), ctx.user_id)
    # The value never goes in the audit log
    audit(ctx, "workflow_secret.save", "workflow_secret", name, {"created": created})
    return {"name": name, "created": created}


@router.delete("/workflow-secrets/{name}")
def delete_secret(name: str, force: bool = False, ctx: AuthContext = Depends(require_role("editor"))) -> Dict[str, Any]:
    _check_secret_name(name)
    used_by = store.workflows_using_secret(ctx.workspace_id, name)
    if used_by and not force:
        raise HTTPException(status_code=409, detail={"message": f"{name} is used by {', '.join(used_by)}. "
                                                                "Delete it anyway?", "used_by": used_by})
    if not store.delete_secret(ctx.workspace_id, name):
        raise HTTPException(status_code=404, detail="Secret not found.")
    audit(ctx, "workflow_secret.delete", "workflow_secret", name, {"used_by": used_by})
    return {"deleted": name}


# ---------------------------------------------------------------------------
# Webhook trigger
# ---------------------------------------------------------------------------

def _hook_out(hook: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if hook is None:
        return {"enabled": False}
    return {"enabled": True, "token_hint": hook["token_hint"], "created_at": _iso(hook["created_at"]),
            "last_called_at": _iso(hook["last_called_at"])}


@router.get("/workflows/{workflow_id}/hook")
def get_hook(workflow_id: str, ctx: AuthContext = Depends(require_role("viewer"))) -> Dict[str, Any]:
    _get_workflow_or_404(ctx, workflow_id)
    return _hook_out(store.get_hook(workflow_id))


@router.post("/workflows/{workflow_id}/hook")
def create_hook(workflow_id: str, ctx: AuthContext = Depends(require_role("editor"))) -> Dict[str, Any]:
    """A new URL; any earlier one stops working. The full URL is only shown in this answer."""
    _get_workflow_or_404(ctx, workflow_id)
    token = pysecrets.token_urlsafe(32)
    hook = store.put_hook(ctx.workspace_id, workflow_id, _token_hash(token), token[-4:], ctx.user_id)
    audit(ctx, "workflow.hook_create", "workflow", workflow_id)
    return {**_hook_out(hook), "url": f"{config.SITE_URL.rstrip('/')}/api/py/workflow-hooks/{token}"}


@router.delete("/workflows/{workflow_id}/hook")
def delete_hook(workflow_id: str, ctx: AuthContext = Depends(require_role("editor"))) -> Dict[str, Any]:
    _get_workflow_or_404(ctx, workflow_id)
    if not store.delete_hook(workflow_id):
        raise HTTPException(status_code=404, detail="This workflow has no webhook.")
    audit(ctx, "workflow.hook_delete", "workflow", workflow_id)
    return {"enabled": False}


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


_hook_calls: Dict[str, Deque[float]] = {}
_hook_lock = threading.Lock()


def _rate_limited(key: str) -> bool:
    now = time.monotonic()
    with _hook_lock:
        calls = _hook_calls.setdefault(key, deque())
        while calls and now - calls[0] > 60:
            calls.popleft()
        if len(calls) >= HOOK_RATE_PER_MIN:
            return True
        calls.append(now)
        return False


KEEP_HEADERS = ("content-type", "user-agent")
DROP_HEADERS = ("x-signature-256", "x-forwarded-for", "x-forwarded-host", "x-forwarded-proto", "x-real-ip",
                "x-workspace-id")


@router.post("/workflow-hooks/{token}", status_code=202)
async def call_hook(token: str, request: Request) -> Dict[str, Any]:
    """Public: starts the workflow's published version. No sign-in; the token is the credential."""
    if len(token) > 100:
        raise HTTPException(status_code=404, detail="Unknown webhook.")
    token_hash = _token_hash(token)
    if _rate_limited(token_hash):
        raise HTTPException(status_code=429, detail="Too many calls to this webhook. Try again in a minute.")
    hook = await asyncio.to_thread(store.hook_by_token_hash, token_hash)
    if hook is None:
        raise HTTPException(status_code=404, detail="Unknown webhook.")

    raw = await request.body()
    if len(raw) > HOOK_MAX_BODY:
        raise HTTPException(status_code=413, detail="The body can be 256 KB at most.")
    ws, workflow_id = str(hook["workspace_id"]), str(hook["workflow_id"])
    wf = await asyncio.to_thread(store.get_workflow, ws, workflow_id)
    if wf is None or wf["status"] == "archived" or wf["published_version"] is None:
        raise HTTPException(status_code=409, detail="This workflow isn't published.")
    version = await asyncio.to_thread(store.get_version, workflow_id, wf["published_version"])
    definition = version["definition"]
    trigger = next((n for n in definition["nodes"] if n["type"].startswith("trigger.")), None)
    if trigger is None or trigger["type"] != "trigger.webhook":
        raise HTTPException(status_code=409, detail="The published version doesn't start from a webhook.")

    cfg = trigger.get("config") or {}
    if cfg.get("require_signature"):
        stored = store.encrypted_secrets(ws, [cfg.get("signature_secret") or ""])
        if not stored or not crypto.is_configured():
            raise HTTPException(status_code=503, detail="The webhook's signing secret is missing.")
        key = crypto.decrypt(next(iter(stored.values()))).encode()
        expected = "sha256=" + hmac.new(key, raw, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, request.headers.get("x-signature-256", "")):
            raise HTTPException(status_code=401, detail="The X-Signature-256 header doesn't match the body.")

    body: Any = None
    if raw:
        if "json" in request.headers.get("content-type", ""):
            try:
                body = json.loads(raw)
            except json.JSONDecodeError:
                raise HTTPException(status_code=400, detail="The body isn't valid JSON.")
        else:
            body = raw.decode("utf-8", errors="replace")
    headers = {k: v[:500] for k, v in request.headers.items()
               if (k in KEEP_HEADERS or k.startswith("x-")) and k not in DROP_HEADERS and not k.startswith("x-forwarded")}
    run_input = {"body": body, "query": dict(list(request.query_params.items())[:50]),
                 "headers": dict(list(headers.items())[:30]), "received_at": datetime.now(timezone.utc).isoformat()}

    errors = await asyncio.to_thread(validator.validate, definition, store.secret_names(ws))
    if errors:
        raise HTTPException(status_code=409, detail="The published version can't run: " + errors[0]["message"])
    key = request.headers.get("idempotency-key")
    return await asyncio.to_thread(
        _queue_run, workspace_id=ws, user_id=None, wf=wf, definition=definition, version=wf["published_version"],
        run_input=run_input, source="webhook", idempotency_key=f"hook:{key[:200]}" if key else None)


# ---------------------------------------------------------------------------
# Schedule trigger
# ---------------------------------------------------------------------------

def _schedule_out(row: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if row is None:
        return {"schedule": None}
    upcoming: List[str] = []
    if row["enabled"]:
        try:
            upcoming = [t.isoformat() for t in cron.upcoming(cron.parse(row["cron"]), row["timezone"],
                                                              datetime.now(timezone.utc), 3)]
        except cron.CronError:
            pass
    return {"schedule": {"cron": row["cron"], "timezone": row["timezone"], "enabled": row["enabled"],
                         "next_run_at": _iso(row["next_run_at"]) if row["enabled"] else None,
                         "last_run_at": _iso(row["last_run_at"]), "last_error": row["last_error"],
                         "upcoming": upcoming}}


@router.get("/workflows/{workflow_id}/schedule")
def get_schedule(workflow_id: str, ctx: AuthContext = Depends(require_role("viewer"))) -> Dict[str, Any]:
    _get_workflow_or_404(ctx, workflow_id)
    return _schedule_out(store.get_schedule(workflow_id))


class ScheduleUpdate(BaseModel):
    enabled: bool


@router.put("/workflows/{workflow_id}/schedule")
def update_schedule(workflow_id: str, req: ScheduleUpdate,
                    ctx: AuthContext = Depends(require_role("editor"))) -> Dict[str, Any]:
    _get_workflow_or_404(ctx, workflow_id)
    row = store.set_schedule_enabled(workflow_id, req.enabled)
    if row is None:
        raise HTTPException(status_code=404, detail="Publish a version that starts on a schedule first.")
    audit(ctx, "workflow.schedule_" + ("resume" if req.enabled else "pause"), "workflow", workflow_id)
    return _schedule_out(row)


# ---------------------------------------------------------------------------
# Workspace tables
# ---------------------------------------------------------------------------

@router.get("/workflow-tables")
def list_tables(ctx: AuthContext = Depends(require_role("viewer"))) -> Dict[str, Any]:
    return {"items": [{"name": t["name"], "rows": t["rows"], "updated_at": _iso(t["updated_at"])}
                      for t in store.list_tables(ctx.workspace_id)],
            "can_edit": ctx.has_role("editor"), "max_rows": store.MAX_ROWS_PER_WORKSPACE}


@router.get("/workflow-tables/{name}/rows")
def table_rows(name: str, limit: int = Query(default=100, ge=1, le=500),
               ctx: AuthContext = Depends(require_role("viewer"))) -> Dict[str, Any]:
    rows = store.read_rows(ctx.workspace_id, name, limit=limit)
    return {"items": [{"id": str(r["id"]), "key": r["key"], "data": r["data"], "created_at": _iso(r["created_at"]),
                       "updated_at": _iso(r["updated_at"])} for r in rows]}


@router.delete("/workflow-tables/{name}")
def delete_table(name: str, ctx: AuthContext = Depends(require_role("editor"))) -> Dict[str, Any]:
    n = store.delete_table(ctx.workspace_id, name)
    if not n:
        raise HTTPException(status_code=404, detail="Table not found.")
    audit(ctx, "workflow_table.delete", "workflow_table", name, {"rows": n})
    return {"deleted": name, "rows": n}


@router.delete("/workflow-tables/{name}/rows/{row_id}")
def delete_table_row(name: str, row_id: str, ctx: AuthContext = Depends(require_role("editor"))) -> Dict[str, Any]:
    if not store.delete_row(ctx.workspace_id, name, row_id):
        raise HTTPException(status_code=404, detail="Row not found.")
    return {"deleted": row_id}
