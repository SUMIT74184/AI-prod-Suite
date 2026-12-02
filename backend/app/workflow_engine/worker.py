"""
workflow_engine/worker.py
=========================
Claims queued runs and executes them.

    python -m app.workflow_engine.worker          # a separate worker process
    WORKFLOW_WORKER=inline (default)              # the API process runs one in a thread

The workflow_runs table is the queue. A worker claims a run with
FOR UPDATE SKIP LOCKED, so several workers can share the queue, and holds it
with a lease it renews every few seconds. If a worker dies, its lease
expires, recover_expired() puts the run back in the queue, and the next
worker continues it without repeating the steps that already succeeded.
A run that loses its worker MAX_CLAIMS times is failed instead.

On a clean stop (SIGTERM, API shutdown) running runs are handed back to the
queue at once instead of waiting for their leases to expire.

Every SCHEDULE_EVERY_S the worker also queues runs for schedule triggers that
are due (store.fire_due_schedules; safe with several workers).
"""

import asyncio
import logging
import os
import signal
import socket
import threading
import time
import uuid
from typing import Dict, Optional

from sqlalchemy import func, select, update

from app import config
from app.core.db import transaction
from app.core.schema import step_runs, workflow_runs
from app.workflow_engine import store
from app.workflow_engine.executor import RunExecutor

logger = logging.getLogger(__name__)

LEASE_S = 30.0
RENEW_S = 2.0
POLL_S = 1.0
RECOVER_EVERY_S = 10.0
CLEANUP_EVERY_S = 3600.0
SCHEDULE_EVERY_S = 5.0
MAX_CLAIMS = 3


def release(run_id: str, owner: str) -> None:
    """Hand a run back to the queue (clean shutdown). Finished steps are kept."""
    with transaction() as conn:
        n = conn.execute(update(workflow_runs).where(
            workflow_runs.c.id == run_id, workflow_runs.c.lease_owner == owner,
            workflow_runs.c.status == "running",
        ).values(status="queued", lease_owner=None, lease_expires_at=None,
                 claims=func.greatest(workflow_runs.c.claims - 1, 0))).rowcount
        if n:
            conn.execute(update(step_runs).where(step_runs.c.run_id == run_id, step_runs.c.status.in_(
                ("running", "cancelled"))).values(status="pending"))
            store.append_event(conn, run_id, "run.requeued", payload={"reason": "worker stopped"})


class Worker:
    def __init__(self, *, owner: Optional[str] = None, concurrency: Optional[int] = None,
                 lease_s: float = LEASE_S, renew_s: float = RENEW_S, poll_s: float = POLL_S):
        self.owner = owner or f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:6]}"
        self.concurrency = concurrency or config.WORKFLOW_WORKER_CONCURRENCY
        self.lease_s, self.renew_s, self.poll_s = lease_s, renew_s, poll_s
        self.active: Dict[str, asyncio.Task] = {}
        self.executors: Dict[str, RunExecutor] = {}
        self._wake: Optional[asyncio.Event] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._stop: Optional[asyncio.Event] = None

    # -- control, callable from any thread ---------------------------------
    def wake(self) -> None:
        """A run was queued: look now instead of at the next poll."""
        if self._loop and self._wake:
            self._loop.call_soon_threadsafe(self._wake.set)

    def stop(self) -> None:
        if self._loop and self._stop:
            self._loop.call_soon_threadsafe(self._stop.set)

    # -- the loop ------------------------------------------------------------
    async def run_forever(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._wake, self._stop = asyncio.Event(), asyncio.Event()
        logger.info("Workflow worker %s started (up to %d runs at once)", self.owner, self.concurrency)
        last_recover = last_cleanup = last_schedule = 0.0
        try:
            while not self._stop.is_set():
                now = time.monotonic()
                try:
                    if now - last_recover > RECOVER_EVERY_S:
                        last_recover = now
                        requeued, failed = store.recover_expired(MAX_CLAIMS)
                        if requeued or failed:
                            logger.warning("Recovered runs: %d requeued, %d failed", len(requeued), len(failed))
                    if now - last_cleanup > CLEANUP_EVERY_S:
                        last_cleanup = now
                        removed = store.cleanup(config.WORKFLOW_RETENTION_DAYS)
                        if removed:
                            logger.info("Removed %d old run events", removed)
                    if now - last_schedule > SCHEDULE_EVERY_S:
                        last_schedule = now
                        fired = store.fire_due_schedules()
                        if fired:
                            logger.info("Schedules queued %d runs", len(fired))
                    self._claim_up_to_capacity()
                except Exception:
                    logger.exception("Workflow worker loop error")
                self._wake.clear()
                try:
                    await asyncio.wait_for(self._wake.wait(), self.poll_s)
                except asyncio.TimeoutError:
                    pass
        finally:
            await self._shutdown()

    def _claim_up_to_capacity(self) -> None:
        while len(self.active) < self.concurrency:
            run_id = store.claim_next(self.owner, self.lease_s)
            if run_id is None:
                return
            self.active[run_id] = asyncio.create_task(self._execute(run_id))

    async def _execute(self, run_id: str) -> str:
        ex = RunExecutor(run_id, self.owner, lease_s=self.lease_s, renew_s=self.renew_s)
        self.executors[run_id] = ex
        try:
            return await ex.execute()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.exception("Run %s crashed in the executor", run_id)
            try:
                store.finish_run(run_id, self.owner, "failed", error=f"Internal error: {exc}"[:500])
            except Exception:
                logger.exception("Could not mark run %s failed", run_id)
            return "failed"
        finally:
            self.active.pop(run_id, None)
            self.executors.pop(run_id, None)
            if self._wake:
                self._wake.set()     # a slot is free

    async def _shutdown(self) -> None:
        if not self.active:
            return
        logger.info("Workflow worker stopping: handing %d runs back to the queue", len(self.active))
        for run_id, task in list(self.active.items()):
            ex = self.executors.get(run_id)
            if ex:
                ex.lost = True       # write nothing more for this run
            task.cancel()
        await asyncio.gather(*self.active.values(), return_exceptions=True)
        with transaction() as conn:
            held = [str(r) for r in conn.execute(
                select(workflow_runs.c.id).where(workflow_runs.c.lease_owner == self.owner,
                                                 workflow_runs.c.status == "running")).scalars()]
        for run_id in held:
            release(run_id, self.owner)

    # -- for tests and scripts -------------------------------------------------
    async def drain(self) -> int:
        """Execute queued runs until the queue is empty. Returns how many ran."""
        self._loop = asyncio.get_running_loop()
        count = 0
        while True:
            run_id = store.claim_next(self.owner, self.lease_s)
            if run_id is None:
                return count
            await self._execute(run_id)
            count += 1


# ---------------------------------------------------------------------------
# In-process worker (WORKFLOW_WORKER=inline)
# ---------------------------------------------------------------------------

_inline: Optional[Worker] = None
_inline_thread: Optional[threading.Thread] = None


def start_inline() -> None:
    """Run a worker on its own event loop in a daemon thread of the API process."""
    global _inline, _inline_thread
    if _inline_thread and _inline_thread.is_alive():
        return
    _inline = Worker()
    _inline_thread = threading.Thread(target=lambda: asyncio.run(_inline.run_forever()),
                                      name="workflow-worker", daemon=True)
    _inline_thread.start()


def stop_inline(timeout: float = 10.0) -> None:
    if _inline and _inline_thread:
        _inline.stop()
        _inline_thread.join(timeout)


def wake() -> None:
    """Called by the API after queuing a run."""
    if _inline:
        _inline.wake()


# ---------------------------------------------------------------------------
# Separate process
# ---------------------------------------------------------------------------

def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    worker = Worker()

    async def run() -> None:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, worker.stop)
        await worker.run_forever()

    asyncio.run(run())


if __name__ == "__main__":
    main()
