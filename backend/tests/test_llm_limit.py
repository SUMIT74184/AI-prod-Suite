"""The process-wide limit on concurrent LLM calls (core/llm_client.py)."""

import threading
import time

import pytest

from app.core import llm_client


def test_a_waiting_call_can_be_cancelled(monkeypatch):
    monkeypatch.setattr(llm_client, "_llm_slots", threading.BoundedSemaphore(1))
    cancel = threading.Event()
    with llm_client.llm_slot():                      # the only slot is taken
        threading.Timer(0.3, cancel.set).start()
        t0 = time.monotonic()
        with pytest.raises(llm_client.LLMCancelled):
            with llm_client.llm_slot(cancel):
                pass
        assert time.monotonic() - t0 < 1.5
    with llm_client.llm_slot(threading.Event()):     # released again
        pass


def test_calls_beyond_the_limit_wait_their_turn(monkeypatch):
    monkeypatch.setattr(llm_client, "_llm_slots", threading.BoundedSemaphore(2))
    running, peak, lock = [0], [0], threading.Lock()

    def call():
        with llm_client.llm_slot():
            with lock:
                running[0] += 1
                peak[0] = max(peak[0], running[0])
            time.sleep(0.1)
            with lock:
                running[0] -= 1

    threads = [threading.Thread(target=call) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert peak[0] == 2
