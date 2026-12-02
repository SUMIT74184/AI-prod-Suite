"""
workflow_engine/store.py
========================
All SQL for workflows, versions, runs, steps, run events and files.

Every read and write that a user can reach is filtered on workspace_id. The
worker functions (claim, lease, steps) work by run id, because a worker
serves every workspace.
"""

import json
import os
import shutil
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import delete, func, insert, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import Connection
from sqlalchemy.exc import IntegrityError

from app import config
from app.core.db import transaction
from app.core.schema import (
    run_events, step_runs, workflow_files, workflow_hooks, workflow_runs, workflow_schedules, workflow_secrets,
    workflow_table_rows, workflow_versions, workflows,
)

ACTIVE_RUN = ("queued", "running")
FINISHED_RUN = ("succeeded", "failed", "cancelled")
FINAL_EVENTS = ("run.succeeded", "run.failed", "run.cancelled")
NOTIFY_CHANNEL = "workflow_run_events"     # pg_notify on every event; see events.py


# ---------------------------------------------------------------------------
# Workflows
# ---------------------------------------------------------------------------

def create_workflow(workspace_id: str, user_id: str, name: str, description: str,
                    definition: Dict[str, Any]) -> Dict[str, Any]:
    with transaction() as conn:
        return dict(conn.execute(
            insert(workflows).values(workspace_id=workspace_id, name=name, description=description,
                                     draft_definition=definition, created_by=user_id)
            .returning(workflows)).mappings().one())


def list_workflows(workspace_id: str, status: Optional[str] = None, q: Optional[str] = None) -> List[Dict[str, Any]]:
    last = (select(workflow_runs.c.status, workflow_runs.c.created_at)
            .where(workflow_runs.c.workflow_id == workflows.c.id)
            .order_by(workflow_runs.c.created_at.desc()).limit(1)
            .lateral("last_run"))
    query = (select(workflows.c.id, workflows.c.name, workflows.c.description, workflows.c.status,
                    workflows.c.published_version, workflows.c.created_at, workflows.c.updated_at,
                    func.jsonb_array_length(workflows.c.draft_definition["nodes"]).label("node_count"),
                    last.c.status.label("last_run_status"), last.c.created_at.label("last_run_at"))
             .select_from(workflows.outerjoin(last, text("true")))
             .where(workflows.c.workspace_id == workspace_id)
             .order_by(workflows.c.updated_at.desc()))
    if status:
        query = query.where(workflows.c.status == status)
    else:
        query = query.where(workflows.c.status != "archived")
    if q:
        query = query.where(workflows.c.name.ilike(f"%{q.replace('%', '').replace('_', '')}%"))
    with transaction() as conn:
        return [dict(r) for r in conn.execute(query).mappings()]


def get_workflow(workspace_id: str, workflow_id: str, conn: Optional[Connection] = None) -> Optional[Dict[str, Any]]:
    if not _is_uuid(workflow_id):
        return None
    q = select(workflows).where(workflows.c.id == workflow_id, workflows.c.workspace_id == workspace_id)
    if conn is not None:
        row = conn.execute(q).mappings().first()
    else:
        with transaction() as c:
            row = c.execute(q).mappings().first()
    return dict(row) if row else None


def update_draft(workspace_id: str, workflow_id: str, values: Dict[str, Any],
                 expected_updated_at: Optional[datetime]) -> Tuple[str, Optional[Dict[str, Any]]]:
    """('ok', row) | ('conflict', current row) | ('missing', None). Optimistic: someone saved since you loaded."""
    with transaction() as conn:
        current = conn.execute(select(workflows).where(
            workflows.c.id == workflow_id, workflows.c.workspace_id == workspace_id)
            .with_for_update()).mappings().first()
        if current is None or current["status"] == "archived":
            return "missing", None
        if expected_updated_at is not None and abs(
                (current["updated_at"] - expected_updated_at).total_seconds()) > 0.0005:
            return "conflict", dict(current)
        row = conn.execute(update(workflows).where(workflows.c.id == workflow_id)
                           .values(**values, updated_at=func.clock_timestamp())
                           .returning(workflows)).mappings().one()
        return "ok", dict(row)


def archive_workflow(workspace_id: str, workflow_id: str) -> str:
    """'ok' | 'missing' | 'active_runs'."""
    with transaction() as conn:
        wf = get_workflow(workspace_id, workflow_id, conn)
        if wf is None or wf["status"] == "archived":
            return "missing"
        active = conn.execute(select(func.count()).select_from(workflow_runs).where(
            workflow_runs.c.workflow_id == workflow_id, workflow_runs.c.status.in_(ACTIVE_RUN))).scalar_one()
        if active:
            return "active_runs"
        conn.execute(update(workflows).where(workflows.c.id == workflow_id)
                     .values(status="archived", updated_at=func.clock_timestamp()))
        conn.execute(delete(workflow_hooks).where(workflow_hooks.c.workflow_id == workflow_id))
        conn.execute(delete(workflow_schedules).where(workflow_schedules.c.workflow_id == workflow_id))
        return "ok"


def publish(workspace_id: str, workflow_id: str, definition: Dict[str, Any], user_id: str) -> Tuple[int, bool]:
    """(version, created). Publishing an unchanged draft returns the latest version."""
    with transaction() as conn:
        conn.execute(select(workflows.c.id).where(workflows.c.id == workflow_id).with_for_update())
        latest = conn.execute(select(workflow_versions.c.version, workflow_versions.c.definition)
                              .where(workflow_versions.c.workflow_id == workflow_id)
                              .order_by(workflow_versions.c.version.desc()).limit(1)).first()
        if latest is not None and latest.definition == definition:
            version, created = latest.version, False
        else:
            version, created = (latest.version + 1 if latest else 1), True
            conn.execute(insert(workflow_versions).values(
                workflow_id=workflow_id, version=version, definition=definition, created_by=user_id))
        conn.execute(update(workflows).where(workflows.c.id == workflow_id, workflows.c.workspace_id == workspace_id)
                     .values(published_version=version, status="active", updated_at=func.clock_timestamp()))
        sync_schedule(conn, workspace_id, workflow_id, definition)
        return version, created


def list_versions(workflow_id: str) -> List[Dict[str, Any]]:
    with transaction() as conn:
        return [dict(r) for r in conn.execute(
            select(workflow_versions.c.version, workflow_versions.c.created_at, workflow_versions.c.created_by)
            .where(workflow_versions.c.workflow_id == workflow_id)
            .order_by(workflow_versions.c.version.desc())).mappings()]


def get_version(workflow_id: str, version: int) -> Optional[Dict[str, Any]]:
    with transaction() as conn:
        row = conn.execute(select(workflow_versions).where(
            workflow_versions.c.workflow_id == workflow_id, workflow_versions.c.version == version)).mappings().first()
    return dict(row) if row else None


# ---------------------------------------------------------------------------
# Runs (API side)
# ---------------------------------------------------------------------------

def run_counts(workspace_id: str) -> Tuple[int, int]:
    """(active runs, runs started in the last 24 hours) for the workspace."""
    with transaction() as conn:
        row = conn.execute(select(
            func.count().filter(workflow_runs.c.status.in_(ACTIVE_RUN)),
            func.count().filter(workflow_runs.c.created_at > func.now() - text("interval '1 day'")),
        ).where(workflow_runs.c.workspace_id == workspace_id)).one()
    return int(row[0]), int(row[1])


def find_by_idempotency_key(workflow_id: str, key: str) -> Optional[Dict[str, Any]]:
    with transaction() as conn:
        row = conn.execute(select(workflow_runs).where(
            workflow_runs.c.workflow_id == workflow_id, workflow_runs.c.idempotency_key == key)).mappings().first()
    return dict(row) if row else None


def insert_run(conn: Connection, *, workspace_id: str, workflow_id: str, user_id: Optional[str],
               version: Optional[int], definition: Dict[str, Any], trigger_type: str, run_input: Dict[str, Any],
               source: str = "editor", reuse: Optional[Dict[str, Dict[str, Any]]] = None,
               reused_from: Optional[str] = None, from_node: Optional[str] = None,
               idempotency_key: Optional[str] = None) -> Dict[str, Any]:
    """Queue a run in the caller's transaction. `reuse` maps node id -> a succeeded step row
    (with data) to copy in, so that step won't run again."""
    run = dict(conn.execute(insert(workflow_runs).values(
        workspace_id=workspace_id, workflow_id=workflow_id, user_id=user_id, version=version,
        definition=definition, trigger_type=trigger_type, input=run_input, from_node=from_node,
        reused_from_run_id=reused_from, idempotency_key=idempotency_key, source=source,
    ).returning(workflow_runs)).mappings().one())
    run_id = str(run["id"])
    for node_id, step in (reuse or {}).items():
        output, path = step["output"], None
        if step.get("output_path"):
            # Copy the file, so this run keeps its data when the old run's is cleaned up
            path = save_blob(run_id, node_id, json.dumps(output).encode())
            output = blob_preview(output)
        conn.execute(insert(step_runs).values(
            run_id=run_id, node_id=node_id, block_type=step["block_type"], status="succeeded",
            attempt=step["attempt"], input=step["input"], output=output, output_path=path,
            output_size=step.get("output_size"), meta=step["meta"], reused=True, started_at=step["started_at"],
            finished_at=step["finished_at"], duration_ms=step["duration_ms"]))
    append_event(conn, run_id, "run.queued", payload={"version": version, "source": source,
                                                       "reused": sorted(reuse or {})})
    return run


def create_run(*, workflow_id: str, idempotency_key: Optional[str] = None, **kw) -> Tuple[Dict[str, Any], bool]:
    """Queue a run. Returns (run, created); created is False when the idempotency key matched an earlier run."""
    try:
        with transaction() as conn:
            return insert_run(conn, workflow_id=workflow_id, idempotency_key=idempotency_key, **kw), True
    except IntegrityError:
        if idempotency_key:
            existing = find_by_idempotency_key(workflow_id, idempotency_key)
            if existing:
                return existing, False
        raise


def get_run(workspace_id: str, run_id: str) -> Optional[Dict[str, Any]]:
    if not _is_uuid(run_id):
        return None
    with transaction() as conn:
        row = conn.execute(select(workflow_runs).where(
            workflow_runs.c.id == run_id, workflow_runs.c.workspace_id == workspace_id)).mappings().first()
    return dict(row) if row else None


def list_runs(workflow_id: str, status: Optional[str], before: Optional[datetime], limit: int) -> List[Dict[str, Any]]:
    q = (select(workflow_runs.c.id, workflow_runs.c.status, workflow_runs.c.version, workflow_runs.c.trigger_type,
                workflow_runs.c.source, workflow_runs.c.user_id, workflow_runs.c.error, workflow_runs.c.error_node_id,
                workflow_runs.c.created_at, workflow_runs.c.started_at, workflow_runs.c.finished_at)
         .where(workflow_runs.c.workflow_id == workflow_id)
         .order_by(workflow_runs.c.created_at.desc()).limit(limit))
    if status:
        q = q.where(workflow_runs.c.status == status)
    if before:
        q = q.where(workflow_runs.c.created_at < before)
    with transaction() as conn:
        return [dict(r) for r in conn.execute(q).mappings()]


def list_workspace_runs(workspace_id: str, statuses: Optional[List[str]], limit: int) -> List[Dict[str, Any]]:
    """The workspace's newest runs across all its workflows, with each workflow's name.
    Runs of archived workflows are left out: they can't be opened any more."""
    q = (select(workflow_runs.c.id, workflow_runs.c.workflow_id, workflows.c.name.label("workflow_name"),
                workflow_runs.c.status, workflow_runs.c.version, workflow_runs.c.trigger_type, workflow_runs.c.source,
                workflow_runs.c.error, workflow_runs.c.error_node_id, workflow_runs.c.created_at,
                workflow_runs.c.started_at, workflow_runs.c.finished_at)
         .select_from(workflow_runs.join(workflows, workflows.c.id == workflow_runs.c.workflow_id))
         .where(workflow_runs.c.workspace_id == workspace_id, workflows.c.status != "archived")
         .order_by(workflow_runs.c.created_at.desc()).limit(limit))
    if statuses:
        q = q.where(workflow_runs.c.status.in_(statuses))
    with transaction() as conn:
        return [dict(r) for r in conn.execute(q).mappings()]


def load_steps(run_id: str, with_data: bool = False) -> Dict[str, Dict[str, Any]]:
    """Step rows by node id. with_data: also input and the full output (read back from the file
    for large outputs)."""
    cols = [step_runs.c.node_id, step_runs.c.block_type, step_runs.c.status, step_runs.c.attempt,
            step_runs.c.error, step_runs.c.meta, step_runs.c.reused, step_runs.c.started_at,
            step_runs.c.finished_at, step_runs.c.duration_ms, step_runs.c.output_size]
    if with_data:
        cols += [step_runs.c.input, step_runs.c.output, step_runs.c.output_path]
    with transaction() as conn:
        rows = {r["node_id"]: dict(r) for r in conn.execute(select(*cols).where(step_runs.c.run_id == run_id)).mappings()}
    if with_data:
        for row in rows.values():
            if row["output_path"]:
                row["output"] = read_blob(row["output_path"])
    return rows


def get_step(run_id: str, node_id: str) -> Optional[Dict[str, Any]]:
    """One step row as stored: for a large output, `output` is a preview and output_path is set."""
    with transaction() as conn:
        row = conn.execute(select(step_runs).where(
            step_runs.c.run_id == run_id, step_runs.c.node_id == node_id)).mappings().first()
    return dict(row) if row else None


def request_cancel(workspace_id: str, run_id: str) -> str:
    """'cancelled' (was still queued) | 'requested' (the worker will stop it) | 'finished' | 'missing'."""
    with transaction() as conn:
        row = conn.execute(select(workflow_runs.c.status).where(
            workflow_runs.c.id == run_id, workflow_runs.c.workspace_id == workspace_id).with_for_update()).first()
        if row is None:
            return "missing"
        if row.status in FINISHED_RUN:
            return "finished"
        if row.status == "queued":
            conn.execute(update(workflow_runs).where(workflow_runs.c.id == run_id).values(
                status="cancelled", cancel_requested=True, finished_at=func.now()))
            append_event(conn, run_id, "run.cancelled")
            return "cancelled"
        conn.execute(update(workflow_runs).where(workflow_runs.c.id == run_id).values(cancel_requested=True))
        return "requested"


# ---------------------------------------------------------------------------
# Run events
# ---------------------------------------------------------------------------

def append_event(conn: Connection, run_id: str, type_: str, node_id: Optional[str] = None,
                 payload: Optional[Dict[str, Any]] = None) -> int:
    """Append one event in the caller's transaction. The counter on the run row orders them."""
    seq = conn.execute(update(workflow_runs).where(workflow_runs.c.id == run_id)
                       .values(event_seq=workflow_runs.c.event_seq + 1)
                       .returning(workflow_runs.c.event_seq)).scalar_one()
    conn.execute(insert(run_events).values(run_id=run_id, seq=seq, type=type_, node_id=node_id,
                                           payload=payload or {}))
    # Delivered when the transaction commits; SSE streams wake up instead of polling
    conn.execute(select(func.pg_notify(NOTIFY_CHANNEL, str(run_id))))
    return seq


def emit(run_id: str, type_: str, node_id: Optional[str] = None, payload: Optional[Dict[str, Any]] = None) -> int:
    with transaction() as conn:
        return append_event(conn, run_id, type_, node_id, payload)


def events_after(run_id: str, after: int, limit: int = 200) -> List[Dict[str, Any]]:
    with transaction() as conn:
        return [dict(r) for r in conn.execute(
            select(run_events.c.seq, run_events.c.type, run_events.c.node_id, run_events.c.payload,
                   run_events.c.created_at)
            .where(run_events.c.run_id == run_id, run_events.c.seq > after)
            .order_by(run_events.c.seq).limit(limit)).mappings()]


# ---------------------------------------------------------------------------
# Worker side: queue, leases, steps
# ---------------------------------------------------------------------------

def claim_next(owner: str, lease_s: float) -> Optional[str]:
    """Take the oldest queued run, or None. SKIP LOCKED lets several workers claim at once."""
    with transaction() as conn:
        pick = (select(workflow_runs.c.id).where(workflow_runs.c.status == "queued")
                .order_by(workflow_runs.c.created_at).limit(1).with_for_update(skip_locked=True)
                .scalar_subquery())
        row = conn.execute(update(workflow_runs).where(workflow_runs.c.id == pick).values(
            status="running", lease_owner=owner, lease_expires_at=func.now() + timedelta(seconds=lease_s),
            claims=workflow_runs.c.claims + 1,
            started_at=func.coalesce(workflow_runs.c.started_at, func.now()),
        ).returning(workflow_runs.c.id, workflow_runs.c.claims)).first()
        if row is None:
            return None
        append_event(conn, row.id, "run.started", payload={"claim": row.claims})
        return str(row.id)


def renew_lease(run_id: str, owner: str, lease_s: float) -> Tuple[bool, bool]:
    """(still ours, cancel requested)."""
    with transaction() as conn:
        row = conn.execute(update(workflow_runs).where(
            workflow_runs.c.id == run_id, workflow_runs.c.lease_owner == owner,
            workflow_runs.c.status == "running",
        ).values(lease_expires_at=func.now() + timedelta(seconds=lease_s))
            .returning(workflow_runs.c.cancel_requested)).first()
    return (row is not None, bool(row and row.cancel_requested))


def recover_expired(max_claims: int) -> Tuple[List[str], List[str]]:
    """Runs whose worker stopped renewing: back to the queue, or failed after too many tries.
    Steps that were mid-flight go back to pending; finished steps are kept and not repeated."""
    with transaction() as conn:
        expired = conn.execute(select(workflow_runs.c.id, workflow_runs.c.claims).where(
            workflow_runs.c.status == "running", workflow_runs.c.lease_expires_at < func.now())
            .with_for_update(skip_locked=True)).all()
        requeued, failed = [], []
        for r in expired:
            rid = str(r.id)
            conn.execute(update(step_runs).where(step_runs.c.run_id == rid, step_runs.c.status == "running")
                         .values(status="pending"))
            if r.claims >= max_claims:
                conn.execute(update(workflow_runs).where(workflow_runs.c.id == rid).values(
                    status="failed", lease_owner=None, finished_at=func.now(),
                    error=f"The worker stopped {r.claims} times while running this workflow."))
                append_event(conn, rid, "run.failed", payload={"error": "worker lost"})
                failed.append(rid)
            else:
                conn.execute(update(workflow_runs).where(workflow_runs.c.id == rid).values(
                    status="queued", lease_owner=None, lease_expires_at=None))
                append_event(conn, rid, "run.requeued")
                requeued.append(rid)
        return requeued, failed


def load_run(run_id: str) -> Optional[Dict[str, Any]]:
    with transaction() as conn:
        row = conn.execute(select(workflow_runs).where(workflow_runs.c.id == run_id)).mappings().first()
    return dict(row) if row else None


def save_step(run_id: str, node_id: str, block_type: str, *, event: Optional[Tuple[str, Dict[str, Any]]] = None,
              **values) -> None:
    """Upsert a step row and, in the same transaction, append its event."""
    with transaction() as conn:
        conn.execute(pg_insert(step_runs).values(run_id=run_id, node_id=node_id, block_type=block_type, **values)
                     .on_conflict_do_update(index_elements=["run_id", "node_id"], set_=values))
        if event:
            append_event(conn, run_id, event[0], node_id, event[1])


def finish_run(run_id: str, owner: str, status: str, *, result: Any = None, error: Optional[str] = None,
               error_node_id: Optional[str] = None, event_payload: Optional[Dict[str, Any]] = None) -> bool:
    """Close the run if this worker still holds it. Returns False if the lease was lost."""
    with transaction() as conn:
        done = conn.execute(update(workflow_runs).where(
            workflow_runs.c.id == run_id, workflow_runs.c.lease_owner == owner,
            workflow_runs.c.status == "running",
        ).values(status=status, result=result, error=error, error_node_id=error_node_id,
                 finished_at=func.now(), lease_owner=None, lease_expires_at=None)).rowcount
        if done:
            append_event(conn, run_id, f"run.{status}", payload=event_payload or {})
        return bool(done)


def cleanup(retention_days: int) -> int:
    """Drop events and step data of runs that finished more than retention_days ago."""
    cutoff = func.now() - timedelta(days=retention_days)
    with transaction() as conn:
        old = select(workflow_runs.c.id).where(workflow_runs.c.status.in_(FINISHED_RUN),
                                               workflow_runs.c.finished_at < cutoff)
        n = conn.execute(delete(run_events).where(run_events.c.run_id.in_(old))).rowcount
        with_files = [str(r) for r in conn.execute(select(step_runs.c.run_id.distinct()).where(
            step_runs.c.run_id.in_(old), step_runs.c.output_path.isnot(None))).scalars()]
        conn.execute(update(step_runs).where(step_runs.c.run_id.in_(old), or_(
            step_runs.c.input.isnot(None), step_runs.c.output.isnot(None))).values(
            input=None, output=None, output_path=None))
    for run_id in with_files:
        shutil.rmtree(files_dir() / "_steps" / run_id, ignore_errors=True)
    return n


# ---------------------------------------------------------------------------
# Files
# ---------------------------------------------------------------------------

def files_dir() -> Path:
    d = Path(config.WORKFLOW_FILES_DIR)
    d.mkdir(parents=True, exist_ok=True)
    return d


def save_file(workspace_id: str, user_id: str, name: str, mime: str, data: bytes) -> Dict[str, Any]:
    file_id = str(uuid.uuid4())
    ext = os.path.splitext(name)[1].lower()
    rel = f"{workspace_id}/{file_id}{ext}"
    path = files_dir() / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    with transaction() as conn:
        return dict(conn.execute(insert(workflow_files).values(
            id=file_id, workspace_id=workspace_id, user_id=user_id, name=name, mime=mime,
            size=len(data), path=rel).returning(workflow_files)).mappings().one())


def get_file(workspace_id: str, file_id: str) -> Optional[Dict[str, Any]]:
    if not _is_uuid(file_id):
        return None
    with transaction() as conn:
        row = conn.execute(select(workflow_files).where(
            workflow_files.c.id == file_id, workflow_files.c.workspace_id == workspace_id)).mappings().first()
    return dict(row) if row else None


def file_path(row: Dict[str, Any]) -> Path:
    path = (files_dir() / row["path"]).resolve()
    if files_dir().resolve() not in path.parents:
        raise ValueError("file path escapes the file store")
    return path


def _is_uuid(value: str) -> bool:
    try:
        uuid.UUID(str(value))
        return True
    except ValueError:
        return False


# ---------------------------------------------------------------------------
# Large step outputs: kept in a JSON file; the row holds a preview
# ---------------------------------------------------------------------------

BLOB_THRESHOLD_BYTES = 256 * 1024
PREVIEW_CHARS = 2000


def save_blob(run_id: str, node_id: str, data: bytes) -> str:
    rel = f"_steps/{run_id}/{node_id}.json"
    path = files_dir() / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return rel


def read_blob(rel: str) -> Any:
    path = (files_dir() / rel).resolve()
    if files_dir().resolve() not in path.parents or not path.exists():
        return None
    return json.loads(path.read_bytes())


def blob_preview(output: Any) -> Dict[str, Any]:
    text_ = json.dumps(output, ensure_ascii=False)
    return {"$preview": text_[:PREVIEW_CHARS], "$size": len(text_.encode())}


# ---------------------------------------------------------------------------
# Secrets
# ---------------------------------------------------------------------------

def list_secrets(workspace_id: str) -> List[Dict[str, Any]]:
    with transaction() as conn:
        return [dict(r) for r in conn.execute(
            select(workflow_secrets.c.name, workflow_secrets.c.created_by, workflow_secrets.c.created_at,
                   workflow_secrets.c.updated_at)
            .where(workflow_secrets.c.workspace_id == workspace_id).order_by(workflow_secrets.c.name)).mappings()]


def secret_names(workspace_id: str) -> set:
    return {r["name"] for r in list_secrets(workspace_id)}


def put_secret(workspace_id: str, name: str, encrypted: str, user_id: str) -> bool:
    """Returns True if it was new."""
    with transaction() as conn:
        row = conn.execute(
            pg_insert(workflow_secrets)
            .values(workspace_id=workspace_id, name=name, value_encrypted=encrypted, created_by=user_id)
            .on_conflict_do_update(index_elements=["workspace_id", "name"],
                                   set_={"value_encrypted": encrypted, "updated_at": func.now()})
            .returning(text("xmax = 0 AS inserted"))).first()
    return bool(row.inserted)


def delete_secret(workspace_id: str, name: str) -> bool:
    with transaction() as conn:
        return conn.execute(delete(workflow_secrets).where(
            workflow_secrets.c.workspace_id == workspace_id, workflow_secrets.c.name == name)).rowcount > 0


def encrypted_secrets(workspace_id: str, names: List[str]) -> Dict[str, str]:
    if not names:
        return {}
    with transaction() as conn:
        return {r.name: r.value_encrypted for r in conn.execute(
            select(workflow_secrets.c.name, workflow_secrets.c.value_encrypted).where(
                workflow_secrets.c.workspace_id == workspace_id, workflow_secrets.c.name.in_(names)))}


def workflows_using_secret(workspace_id: str, name: str) -> List[str]:
    """Names of live workflows whose draft or published version mentions {{secrets.NAME}}."""
    needle = f"secrets.{name}"
    with transaction() as conn:
        rows = conn.execute(
            select(workflows.c.name, workflows.c.draft_definition, workflow_versions.c.definition)
            .select_from(workflows.outerjoin(workflow_versions, (workflow_versions.c.workflow_id == workflows.c.id)
                                             & (workflow_versions.c.version == workflows.c.published_version)))
            .where(workflows.c.workspace_id == workspace_id, workflows.c.status != "archived")).all()
    return sorted({r.name for r in rows if needle in json.dumps(r.draft_definition) or
                   (r.definition is not None and needle in json.dumps(r.definition))})


# ---------------------------------------------------------------------------
# Webhook trigger
# ---------------------------------------------------------------------------

def get_hook(workflow_id: str) -> Optional[Dict[str, Any]]:
    with transaction() as conn:
        row = conn.execute(select(workflow_hooks).where(workflow_hooks.c.workflow_id == workflow_id)).mappings().first()
    return dict(row) if row else None


def put_hook(workspace_id: str, workflow_id: str, token_hash: str, hint: str, user_id: str) -> Dict[str, Any]:
    values = {"token_hash": token_hash, "token_hint": hint, "created_by": user_id, "created_at": func.now(),
              "last_called_at": None}
    with transaction() as conn:
        return dict(conn.execute(
            pg_insert(workflow_hooks).values(workflow_id=workflow_id, workspace_id=workspace_id, **values)
            .on_conflict_do_update(index_elements=["workflow_id"], set_=values)
            .returning(workflow_hooks)).mappings().one())


def delete_hook(workflow_id: str) -> bool:
    with transaction() as conn:
        return conn.execute(delete(workflow_hooks).where(workflow_hooks.c.workflow_id == workflow_id)).rowcount > 0


def hook_by_token_hash(token_hash: str) -> Optional[Dict[str, Any]]:
    with transaction() as conn:
        row = conn.execute(select(workflow_hooks).where(workflow_hooks.c.token_hash == token_hash)).mappings().first()
        if row:
            conn.execute(update(workflow_hooks).where(workflow_hooks.c.workflow_id == row["workflow_id"])
                         .values(last_called_at=func.now()))
    return dict(row) if row else None


# ---------------------------------------------------------------------------
# Schedule trigger
# ---------------------------------------------------------------------------

def sync_schedule(conn: Connection, workspace_id: str, workflow_id: str, definition: Dict[str, Any]) -> None:
    """After a publish: a schedule row exists exactly when the published trigger is a schedule.
    Pausing (enabled=false) survives republishing."""
    from app.workflow_engine import cron
    trigger = next((n for n in definition.get("nodes", []) if n.get("type", "").startswith("trigger.")), None)
    if not trigger or trigger["type"] != "trigger.schedule":
        conn.execute(delete(workflow_schedules).where(workflow_schedules.c.workflow_id == workflow_id))
        return
    cfg = trigger.get("config") or {}
    expr, tz = cfg.get("cron", ""), cfg.get("timezone") or "UTC"
    nxt = cron.next_after(cron.parse(expr), tz, datetime.now(timezone.utc))
    values = {"cron": expr, "timezone": tz, "next_run_at": nxt, "last_error": None, "updated_at": func.now()}
    conn.execute(pg_insert(workflow_schedules).values(workflow_id=workflow_id, workspace_id=workspace_id, **values)
                 .on_conflict_do_update(index_elements=["workflow_id"], set_=values))


def get_schedule(workflow_id: str) -> Optional[Dict[str, Any]]:
    with transaction() as conn:
        row = conn.execute(select(workflow_schedules).where(
            workflow_schedules.c.workflow_id == workflow_id)).mappings().first()
    return dict(row) if row else None


def set_schedule_enabled(workflow_id: str, enabled: bool) -> Optional[Dict[str, Any]]:
    from app.workflow_engine import cron
    with transaction() as conn:
        row = conn.execute(select(workflow_schedules).where(
            workflow_schedules.c.workflow_id == workflow_id).with_for_update()).mappings().first()
        if row is None:
            return None
        values: Dict[str, Any] = {"enabled": enabled, "updated_at": func.now()}
        if enabled:   # resuming: next time from now, no catching up on what was missed
            values["next_run_at"] = cron.next_after(cron.parse(row["cron"]), row["timezone"], datetime.now(timezone.utc))
            values["last_error"] = None
        return dict(conn.execute(update(workflow_schedules).where(workflow_schedules.c.workflow_id == workflow_id)
                                 .values(**values).returning(workflow_schedules)).mappings().one())


def fire_due_schedules(now: Optional[datetime] = None, limit: int = 20) -> List[str]:
    """Queue a run for every schedule that is due, and move each to its next time, in one
    transaction per schedule (SKIP LOCKED: safe with several workers). A schedule that was
    missed while no worker ran fires once, not once per missed time. Returns new run ids."""
    from app.workflow_engine import cron
    now = now or datetime.now(timezone.utc)
    fired: List[str] = []
    for _ in range(limit):
        with transaction() as conn:
            row = conn.execute(
                select(workflow_schedules, workflows.c.published_version, workflows.c.status.label("wf_status"))
                .select_from(workflow_schedules.join(workflows, workflows.c.id == workflow_schedules.c.workflow_id))
                .where(workflow_schedules.c.enabled.is_(True), workflow_schedules.c.next_run_at <= now)
                .order_by(workflow_schedules.c.next_run_at).limit(1)
                .with_for_update(of=workflow_schedules, skip_locked=True)).mappings().first()
            if row is None:
                break
            wid, ws = str(row["workflow_id"]), str(row["workspace_id"])
            due = row["next_run_at"]
            nxt = cron.next_after(cron.parse(row["cron"]), row["timezone"], max(now, due))
            values: Dict[str, Any] = {"next_run_at": nxt, "last_run_at": now, "last_error": None}
            version = get_version(wid, row["published_version"]) if row["published_version"] else None
            active, today = conn.execute(select(
                func.count().filter(workflow_runs.c.status.in_(ACTIVE_RUN)),
                func.count().filter(workflow_runs.c.created_at > func.now() - text("interval '1 day'")),
            ).where(workflow_runs.c.workspace_id == ws)).one()
            if row["wf_status"] == "archived" or version is None:
                values["enabled"], values["last_error"] = False, "The workflow isn't published."
            elif active >= config.WORKFLOW_MAX_ACTIVE_RUNS:
                values["last_error"] = f"Skipped at {due:%Y-%m-%d %H:%M} UTC: {active} runs were already going."
            elif today >= config.WORKFLOW_MAX_RUNS_PER_DAY:
                values["last_error"] = f"Skipped at {due:%Y-%m-%d %H:%M} UTC: the daily run limit was reached."
            else:
                run = insert_run(conn, workspace_id=ws, workflow_id=wid, user_id=None,
                                 version=row["published_version"], definition=version["definition"],
                                 trigger_type="trigger.schedule", source="schedule",
                                 run_input={"scheduled_for": due.isoformat(), "fired_at": now.isoformat()},
                                 idempotency_key=f"schedule:{due.isoformat()}")
                fired.append(str(run["id"]))
            conn.execute(update(workflow_schedules).where(workflow_schedules.c.workflow_id == wid).values(**values))
    return fired


# ---------------------------------------------------------------------------
# Workspace tables (the "Read from table" / "Save to table" blocks)
# ---------------------------------------------------------------------------

MAX_ROWS_PER_WORKSPACE = 10_000
MAX_TABLES_PER_WORKSPACE = 50


class TableLimit(Exception):
    pass


def write_row(workspace_id: str, table_name: str, data: Dict[str, Any], key: Optional[str],
              written_by: str) -> Dict[str, Any]:
    """Insert, or with a key update the row with that key. A step that runs again after a crash
    (same written_by) doesn't add a second row."""
    with transaction() as conn:
        counts = conn.execute(select(func.count(), func.count(workflow_table_rows.c.table_name.distinct()),
                                     func.count().filter(workflow_table_rows.c.table_name == table_name))
                              .where(workflow_table_rows.c.workspace_id == workspace_id)).one()
        if counts[0] >= MAX_ROWS_PER_WORKSPACE:
            raise TableLimit(f"This workspace's tables hold {MAX_ROWS_PER_WORKSPACE} rows at most.")
        if counts[2] == 0 and counts[1] >= MAX_TABLES_PER_WORKSPACE:
            raise TableLimit(f"A workspace can have {MAX_TABLES_PER_WORKSPACE} tables at most.")
        values = {"workspace_id": workspace_id, "table_name": table_name, "key": key, "data": data,
                  "written_by": written_by}
        if key is not None:
            stmt = pg_insert(workflow_table_rows).values(**values).on_conflict_do_update(
                index_elements=["workspace_id", "table_name", "key"],
                set_={"data": data, "written_by": written_by, "updated_at": func.now()})
        else:
            stmt = pg_insert(workflow_table_rows).values(**values).on_conflict_do_nothing(
                index_elements=["workspace_id", "table_name", "written_by"],
                index_where=text("written_by IS NOT NULL"))
        row = conn.execute(stmt.returning(workflow_table_rows, text("xmax = 0 AS inserted"))).mappings().first()
        if row is None:   # the same step already wrote this row
            row = conn.execute(select(workflow_table_rows, text("false AS inserted")).where(
                workflow_table_rows.c.workspace_id == workspace_id, workflow_table_rows.c.table_name == table_name,
                workflow_table_rows.c.written_by == written_by)).mappings().one()
        return dict(row)


def read_rows(workspace_id: str, table_name: str, key: Optional[str] = None, newest_first: bool = True,
              limit: int = 2000) -> List[Dict[str, Any]]:
    q = (select(workflow_table_rows.c.id, workflow_table_rows.c.key, workflow_table_rows.c.data,
                workflow_table_rows.c.created_at, workflow_table_rows.c.updated_at)
         .where(workflow_table_rows.c.workspace_id == workspace_id, workflow_table_rows.c.table_name == table_name)
         .order_by(workflow_table_rows.c.created_at.desc() if newest_first else workflow_table_rows.c.created_at)
         .limit(limit))
    if key is not None:
        q = q.where(workflow_table_rows.c.key == key)
    with transaction() as conn:
        return [dict(r) for r in conn.execute(q).mappings()]


def list_tables(workspace_id: str) -> List[Dict[str, Any]]:
    with transaction() as conn:
        return [dict(r) for r in conn.execute(
            select(workflow_table_rows.c.table_name.label("name"), func.count().label("rows"),
                   func.max(workflow_table_rows.c.updated_at).label("updated_at"))
            .where(workflow_table_rows.c.workspace_id == workspace_id)
            .group_by(workflow_table_rows.c.table_name).order_by(workflow_table_rows.c.table_name)).mappings()]


def delete_table(workspace_id: str, table_name: str) -> int:
    with transaction() as conn:
        return conn.execute(delete(workflow_table_rows).where(
            workflow_table_rows.c.workspace_id == workspace_id,
            workflow_table_rows.c.table_name == table_name)).rowcount


def delete_row(workspace_id: str, table_name: str, row_id: str) -> bool:
    if not _is_uuid(row_id):
        return False
    with transaction() as conn:
        return conn.execute(delete(workflow_table_rows).where(
            workflow_table_rows.c.workspace_id == workspace_id, workflow_table_rows.c.table_name == table_name,
            workflow_table_rows.c.id == row_id)).rowcount > 0


# ---------------------------------------------------------------------------
# Email
# ---------------------------------------------------------------------------

def emails_sent_today(workspace_id: str) -> int:
    """Recipients of email steps that succeeded in the workspace in the last 24 hours."""
    with transaction() as conn:
        return int(conn.execute(
            select(func.coalesce(func.sum(step_runs.c.meta["recipients"].as_integer()), 0))
            .select_from(step_runs.join(workflow_runs, workflow_runs.c.id == step_runs.c.run_id))
            .where(workflow_runs.c.workspace_id == workspace_id, step_runs.c.block_type == "action.send_email",
                   step_runs.c.status == "succeeded", step_runs.c.reused.is_(False),
                   step_runs.c.finished_at > func.now() - text("interval '1 day'"))).scalar_one())
