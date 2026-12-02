"""
workflow_engine/events.py
=========================
Wakes SSE streams when a run gets a new event, instead of each stream
polling the database.

store.append_event() calls pg_notify('workflow_run_events', run_id) in the
same transaction, so the notification is sent when the event is committed,
whichever process wrote it (an inline worker or a separate one). One thread
per API process LISTENs on a dedicated connection and wakes the streams
waiting for that run.

If the listener can't connect, waiters still wake every FALLBACK_S seconds
and read the table, so a stream is slower but never stuck.
"""

import asyncio
import logging
import threading
from typing import Dict, Set, Tuple

import psycopg

from app import config
from app.workflow_engine.store import NOTIFY_CHANNEL

logger = logging.getLogger(__name__)

FALLBACK_S = 5.0
RECONNECT_S = 3.0


class EventHub:
    def __init__(self) -> None:
        self._waiters: Dict[str, Set[Tuple[asyncio.AbstractEventLoop, asyncio.Event]]] = {}
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self.connected = threading.Event()

    def _dsn(self) -> str:
        return config.DATABASE_URL.replace("postgresql+psycopg://", "postgresql://", 1)

    def _ensure_started(self) -> None:
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._thread = threading.Thread(target=self._listen, name="workflow-events", daemon=True)
            self._thread.start()

    def _listen(self) -> None:
        while True:
            try:
                with psycopg.connect(self._dsn(), autocommit=True) as conn:
                    conn.execute(f"LISTEN {NOTIFY_CHANNEL}")
                    self.connected.set()
                    for note in conn.notifies():
                        self._wake(note.payload)
            except Exception as exc:
                self.connected.clear()
                logger.warning("Workflow event listener disconnected (%s); retrying", exc)
                self._wake_all()            # let waiters fall back to reading the table
                threading.Event().wait(RECONNECT_S)

    def _wake(self, run_id: str) -> None:
        with self._lock:
            waiters = list(self._waiters.get(run_id, ()))
        for loop, ev in waiters:
            loop.call_soon_threadsafe(ev.set)

    def _wake_all(self) -> None:
        with self._lock:
            waiters = [w for ws in self._waiters.values() for w in ws]
        for loop, ev in waiters:
            loop.call_soon_threadsafe(ev.set)

    def subscribe(self, run_id: str) -> "Subscription":
        """Call from the event loop. Subscribe before reading the table, then clear() before each
        read, so an event committed between the read and the wait still wakes you."""
        self._ensure_started()
        sub = Subscription(self, run_id, asyncio.get_running_loop())
        with self._lock:
            self._waiters.setdefault(run_id, set()).add(sub.entry)
        return sub

    def _remove(self, run_id: str, entry) -> None:
        with self._lock:
            ws = self._waiters.get(run_id)
            if ws is not None:
                ws.discard(entry)
                if not ws:
                    self._waiters.pop(run_id, None)


class Subscription:
    def __init__(self, hub: EventHub, run_id: str, loop: asyncio.AbstractEventLoop):
        self.hub, self.run_id = hub, run_id
        self.event = asyncio.Event()
        self.entry = (loop, self.event)

    def clear(self) -> None:
        self.event.clear()

    async def wait(self, timeout: float = FALLBACK_S) -> bool:
        """True when woken by a new event, False after the timeout."""
        try:
            await asyncio.wait_for(self.event.wait(), timeout)
            return True
        except asyncio.TimeoutError:
            return False

    def close(self) -> None:
        self.hub._remove(self.run_id, self.entry)


hub = EventHub()
