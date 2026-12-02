"""
core/llm_client.py
==================
Text generation for the whole backend. Every module (chat, generators, the code
reviewer, web research, workflow AI steps) calls these functions instead of a
provider directly.

Which model and whose key a call uses comes from its route (core/llm_routing.py):

    included models   the server's keys: OpenRouter (OPENROUTER_API_KEY) if set,
                      else Google Gemini (GEMINI_API_KEY)
    own key           a key the workspace added in Settings -> AI models
                      (core/llm_connectors.py). If it fails before any text has
                      arrived (rejected, out of credit, rate limited, provider
                      down) and the workspace allows it, the call is retried on
                      the included models.

A call uses the route put in place with llm_routing.scope()/use(), or the one
passed as `route=`; with neither, the included models.

Usage:
    from app.core.llm_client import generate_text

    text = generate_text("Write a haiku about Python.")
"""

import os
import json
import time
import logging
import threading
from contextlib import contextmanager
from typing import Any, Callable, Dict, Generator, Iterator, List, Optional
import httpx
# Importing config loads backend/.env, the backend's only env file
from app.config import OPENROUTER_MODEL
from app.core import llm_connectors, llm_routing
from app.core.llm_errors import LLMCancelled, LLMNotConfigured   # noqa: F401  (re-exported)
from app.core.llm_routing import Route

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Read keys at import time
# ---------------------------------------------------------------------------

OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY", "").strip()
SITE_URL           = os.environ.get("SITE_URL", "http://localhost:3000")
SITE_NAME          = os.environ.get("SITE_NAME", "AI Productivity Suite")

# ---------------------------------------------------------------------------
# Limits on concurrent LLM calls
# ---------------------------------------------------------------------------
# Calls on the included models share one limit for the whole process: chat, the
# code reviewer, web research and workflow runs, so a burst in one module can't
# exhaust the server key's rate limit for the others. Each workspace key gets a
# limit of its own, so a workspace on its own key never waits behind the rest.
# A call waits for a free slot; streaming calls hold theirs until the stream ends.

LLM_MAX_CONCURRENCY = max(1, int(os.environ.get("LLM_MAX_CONCURRENCY", "8")))
_llm_slots = threading.BoundedSemaphore(LLM_MAX_CONCURRENCY)
_key_slots: Dict[str, threading.BoundedSemaphore] = {}
_key_slots_lock = threading.Lock()


@contextmanager
def llm_slot(cancel: Optional[threading.Event] = None,
             slots: Optional[threading.BoundedSemaphore] = None) -> Iterator[None]:
    """Hold one LLM slot. With `cancel`, stop waiting (LLMCancelled) as soon as it is set."""
    slots = slots or _llm_slots
    if cancel is None:
        slots.acquire()
    else:
        while not slots.acquire(timeout=0.25):
            if cancel.is_set():
                raise LLMCancelled()
    try:
        yield
    finally:
        slots.release()


def _slots_for(route: Route) -> threading.BoundedSemaphore:
    key_id = route.credential.key_id if route.credential else ""
    with _key_slots_lock:
        if key_id not in _key_slots:
            _key_slots[key_id] = threading.BoundedSemaphore(LLM_MAX_CONCURRENCY)
        return _key_slots[key_id]


# Lazy-import gemini only when needed so the backend doesn't crash if
# google-genai isn't installed when OpenRouter is being used.
_gemini_client = None
_GEMINI_MODEL  = None

def _get_gemini():
    """Lazily initialise and return (gemini_client, model_name)."""
    global _gemini_client, _GEMINI_MODEL
    if _gemini_client is None:
        from app.core.gemini_client import gemini_client, GENERATION_MODEL
        if gemini_client is None:
            raise LLMNotConfigured(llm_routing.NO_MODEL)
        _gemini_client = gemini_client
        _GEMINI_MODEL  = GENERATION_MODEL
    return _gemini_client, _GEMINI_MODEL


# ---------------------------------------------------------------------------
# A workspace's own key, with fallback to the included models
# ---------------------------------------------------------------------------

def _worth_falling_back(exc: BaseException) -> bool:
    """Failures the included models can get around: the key, its credit or its provider."""
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        return code in (401, 402, 403, 429) or code >= 500
    if isinstance(exc, httpx.TimeoutException):
        return False            # a slow reply would only get slower
    return isinstance(exc, httpx.TransportError)


def _own_key_chunks(route: Route, prompt: str, system: str, timeout: float, cancel: threading.Event,
                    usage: Optional[Dict[str, Any]], fell_back: List[bool]) -> Iterator[str]:
    """Stream from the workspace's key. If it fails before any text and the included models may
    take over, stop quietly and set fell_back[0]; the caller then uses the included models."""
    sent = False
    try:
        with llm_slot(cancel, _slots_for(route)):
            for chunk in llm_connectors.stream(route.credential, route.model, prompt, system=system,
                                               timeout=timeout, cancel=cancel, usage=usage):
                sent = True
                yield chunk
    except LLMCancelled:
        raise
    except Exception as exc:
        if sent or not route.fallback or not _worth_falling_back(exc):
            raise
        logger.warning("[llm_client] %s failed (%s); using the included models instead",
                       route.credential.name, str(exc)[:200])
        if usage is not None:
            usage.clear()
            usage["fallback_reason"] = str(exc)[:200]
        fell_back[0] = True


def _route(route: Optional[Route]) -> Route:
    return route or llm_routing.current()


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def generate_text(prompt: str, model: str = "", timeout: float = 90.0, route: Optional[Route] = None) -> str:
    """
    Generate text with the route's model.

    Args:
        prompt:  The full prompt to send to the model.
        model:   Model override for the included models (ignored with an own key,
                 whose model is chosen in Settings).
        timeout: Seconds to wait for a reply before giving up.
        route:   Which model and key; default: the route in place.

    Raises:
        LLMNotConfigured if the workspace has no model it can use.
    """
    route = _route(route)
    if route.own_key:
        fell_back = [False]
        text = "".join(_own_key_chunks(route, prompt, "", timeout, threading.Event(), None, fell_back))
        if not fell_back[0]:
            return text
    with llm_slot():
        if OPENROUTER_API_KEY:
            return _generate_via_openrouter(prompt, model or OPENROUTER_MODEL, timeout)
        return _generate_via_gemini(prompt)


def generate_text_cancellable(prompt: str, cancel: threading.Event, model: str = "", timeout: float = 90.0,
                              system: str = "", usage: Optional[Dict[str, Any]] = None,
                              on_chunk: Optional[Callable[[str], None]] = None,
                              route: Optional[Route] = None) -> str:
    """
    Like generate_text, but stops as soon as `cancel` is set.

    The reply is streamed so the cancel flag can be checked between chunks;
    leaving the stream closes the connection, which tells the provider to stop
    generating. `timeout` caps the whole call, not just the wait between chunks.

    `system` goes in a separate system message, so instructions stay apart
    from untrusted text in `prompt`. If `usage` is given, it is filled with
    the provider, model, token counts when the provider reports them, and
    billed_to ("workspace" for an own key, "platform" for the included models).
    If `on_chunk` is given, it is called with each piece of text as it arrives
    (used to show a reply while it is being written).

    Raises:
        LLMCancelled if `cancel` was set before the reply finished.
        httpx.TimeoutException if the reply takes longer than `timeout`.
        LLMNotConfigured if the workspace has no model it can use.
    """
    if cancel.is_set():
        raise LLMCancelled()
    route = _route(route)
    if route.own_key:
        fell_back = [False]
        chunks = []
        for chunk in _own_key_chunks(route, prompt, system, timeout, cancel, usage, fell_back):
            chunks.append(chunk)
            if on_chunk:
                on_chunk(chunk)
        if not fell_back[0]:
            return "".join(chunks)
    with llm_slot(cancel):
        if usage is not None:
            usage["billed_to"] = "platform"
        if OPENROUTER_API_KEY:
            return _generate_via_openrouter_cancellable(prompt, model or OPENROUTER_MODEL, cancel, timeout,
                                                        system=system, usage=usage, on_chunk=on_chunk)

        chunks = []
        if usage is not None:
            usage.update(provider="gemini", model=_get_gemini()[1])
        for chunk in _generate_via_gemini_stream(prompt, system=system):
            if cancel.is_set():
                raise LLMCancelled()
            chunks.append(chunk)
            if on_chunk and chunk:
                on_chunk(chunk)
        return "".join(chunks)


def generate_text_stream(prompt: str, model: str = "", route: Optional[Route] = None) -> Generator[str, None, None]:
    """
    Stream a reply with the route's model.

    Pass `route` when the caller is itself a generator served by a streaming
    response: the route in place where the response was created isn't visible
    while it streams.

    Yields:
        Chunks of generated text as they become available.
    """
    route = _route(route)
    if route.own_key:
        fell_back = [False]
        yield from _own_key_chunks(route, prompt, "", 90.0, threading.Event(), None, fell_back)
        if not fell_back[0]:
            return
    with llm_slot():
        if OPENROUTER_API_KEY:
            yield from _generate_via_openrouter_stream(prompt, model or OPENROUTER_MODEL)
        else:
            yield from _generate_via_gemini_stream(prompt)


def get_active_provider(route: Optional[Route] = None) -> str:
    """A human-readable description of the model a route (or the server default) uses."""
    route = route or llm_routing.peek()
    if route is not None and route.own_key:
        return route.describe()
    if OPENROUTER_API_KEY:
        return f"OpenRouter ({OPENROUTER_MODEL})"
    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if gemini_key:
        return "Google Gemini"
    return "None — no API key configured"


# ---------------------------------------------------------------------------
# Internal: OpenRouter
# ---------------------------------------------------------------------------

def _generate_via_openrouter(prompt: str, model: str, timeout: float = 90.0) -> str:
    """Call OpenRouter's OpenAI-compatible /chat/completions endpoint."""
    url = "https://openrouter.ai/api/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {OPENROUTER_API_KEY}",
        "HTTP-Referer": SITE_URL,
        "X-Title": SITE_NAME,
        "Content-Type": "application/json",
    }
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
    }

    logger.info("[llm_client] OpenRouter → model=%s prompt_len=%d", model, len(prompt))

    with httpx.Client(timeout=timeout) as client:
        res = client.post(url, headers=headers, json=payload)
        res.raise_for_status()
        data = res.json()

    if "error" in data:
        err_detail = data["error"]
        if isinstance(err_detail, dict):
            err_msg = err_detail.get("message", str(err_detail))
        else:
            err_msg = str(err_detail)
        raise RuntimeError(f"OpenRouter API error: {err_msg}")

    if "choices" not in data or not data["choices"]:
        raise RuntimeError(f"OpenRouter returned response without choices: {data}")

    content = data["choices"][0]["message"]["content"] or ""
    logger.info("[llm_client] OpenRouter reply len=%d", len(content))
    return content


def _messages(prompt: str, system: str = "") -> List[Dict[str, str]]:
    msgs = [{"role": "system", "content": system}] if system else []
    return msgs + [{"role": "user", "content": prompt}]


def _generate_via_openrouter_cancellable(prompt: str, model: str, cancel: threading.Event, timeout: float,
                                         system: str = "", usage: Optional[Dict[str, Any]] = None,
                                         on_chunk: Optional[Callable[[str], None]] = None) -> str:
    """Stream from OpenRouter, checking `cancel` and the overall deadline on every line."""
    url = "https://openrouter.ai/api/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {OPENROUTER_API_KEY}",
        "HTTP-Referer": SITE_URL,
        "X-Title": SITE_NAME,
        "Content-Type": "application/json",
    }
    payload = {
        "model": model,
        "messages": _messages(prompt, system),
        "stream": True,
    }

    logger.info("[llm_client] OpenRouter cancellable → model=%s prompt_len=%d", model, len(prompt))
    if usage is not None:
        usage.update(provider="openrouter", model=model)
    deadline = time.monotonic() + timeout
    chunks = []

    with httpx.Client(timeout=timeout) as client:
        with client.stream("POST", url, headers=headers, json=payload) as response:
            response.raise_for_status()
            # OpenRouter sends ": OPENROUTER PROCESSING" comment lines while the model
            # thinks, so this loop wakes up regularly even before the first token.
            for line in response.iter_lines():
                if cancel.is_set():
                    logger.info("[llm_client] Cancelled after %d chunks; closing stream", len(chunks))
                    raise LLMCancelled()
                if time.monotonic() > deadline:
                    raise httpx.ReadTimeout(f"no complete reply within {timeout:g} s")
                if not line.startswith("data: "):
                    continue
                data_str = line[6:].strip()
                if data_str == "[DONE]":
                    break
                try:
                    data = json.loads(data_str)
                except json.JSONDecodeError:
                    logger.warning("[llm_client] Failed to parse OpenRouter SSE chunk")
                    continue
                if "error" in data:
                    err = data["error"]
                    raise RuntimeError(f"OpenRouter API error: {err.get('message', err) if isinstance(err, dict) else err}")
                if usage is not None and data.get("usage"):
                    u = data["usage"]
                    usage.update(provider="openrouter", model=data.get("model") or model,
                                 input_tokens=u.get("prompt_tokens"), output_tokens=u.get("completion_tokens"))
                if data.get("choices"):
                    chunk = data["choices"][0].get("delta", {}).get("content") or ""
                    chunks.append(chunk)
                    if on_chunk and chunk:
                        on_chunk(chunk)

    content = "".join(chunks)
    logger.info("[llm_client] OpenRouter cancellable reply len=%d", len(content))
    return content


def _generate_via_openrouter_stream(prompt: str, model: str) -> Generator[str, None, None]:
    """Call OpenRouter's OpenAI-compatible /chat/completions endpoint with streaming."""
    url = "https://openrouter.ai/api/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {OPENROUTER_API_KEY}",
        "HTTP-Referer": SITE_URL,
        "X-Title": SITE_NAME,
        "Content-Type": "application/json",
    }
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "stream": True,
    }

    logger.info("[llm_client] OpenRouter stream → model=%s prompt_len=%d", model, len(prompt))

    with httpx.Client(timeout=90.0) as client:
        with client.stream("POST", url, headers=headers, json=payload) as response:
            response.raise_for_status()
            for line in response.iter_lines():
                if not line:
                    continue
                if line.startswith("data: "):
                    data_str = line[6:].strip()
                    if data_str == "[DONE]":
                        break
                    try:
                        data = json.loads(data_str)
                        if "choices" in data and data["choices"]:
                            delta = data["choices"][0].get("delta", {})
                            chunk = delta.get("content", "")
                            if chunk:
                                yield chunk
                    except Exception as e:
                        logger.warning("[llm_client] Failed to parse OpenRouter SSE chunk: %s", e)


# ---------------------------------------------------------------------------
# Internal: Google Gemini (fallback)
# ---------------------------------------------------------------------------

def _generate_via_gemini(prompt: str) -> str:
    """Call Google Gemini via the google-genai SDK."""
    client, model = _get_gemini()
    logger.info("[llm_client] Gemini → model=%s prompt_len=%d", model, len(prompt))
    response = client.models.generate_content(model=model, contents=prompt)
    return response.text or ""   # None when the reply was blocked or empty


def _generate_via_gemini_stream(prompt: str, system: str = "") -> Generator[str, None, None]:
    """Call Google Gemini stream via the google-genai SDK."""
    client, model = _get_gemini()
    logger.info("[llm_client] Gemini stream → model=%s prompt_len=%d", model, len(prompt))
    config = {"system_instruction": system} if system else None
    response = client.models.generate_content_stream(model=model, contents=prompt, config=config)
    for chunk in response:
        if chunk.text:
            yield chunk.text
