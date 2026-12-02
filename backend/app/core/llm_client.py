"""
core/llm_client.py
==================
Agnostic LLM text generation client for the entire backend.

Priority order:
    1. OpenRouter (OPENROUTER_API_KEY set) — supports 200+ models, incl. free ones
    2. Google Gemini (GEMINI_API_KEY set) — native SDK

All backend modules (generators, web_research_agent, routers/chat)
should import `generate_text` from here instead of calling gemini_client
directly. This makes switching providers transparent to all callers.

Usage:
    from core.llm_client import generate_text

    text = generate_text("Write a haiku about Python.")
"""

import os
import json
import time
import logging
import threading
from contextlib import contextmanager
from typing import Any, Dict, Generator, Iterator, List, Optional
import httpx
# Importing config loads backend/.env, the backend's only env file
from app.config import OPENROUTER_MODEL

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Read keys at import time (fail fast if neither is configured)
# ---------------------------------------------------------------------------

OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY", "").strip()
SITE_URL           = os.environ.get("SITE_URL", "http://localhost:3000")
SITE_NAME          = os.environ.get("SITE_NAME", "AI Productivity Suite")

# ---------------------------------------------------------------------------
# One limit on concurrent LLM calls for the whole process
# ---------------------------------------------------------------------------
# Chat, the code reviewer, web research and workflow runs all share it, so a
# burst in one module can't exhaust the provider's rate limit for the others.
# A call waits for a free slot; streaming calls hold theirs until the stream ends.

LLM_MAX_CONCURRENCY = max(1, int(os.environ.get("LLM_MAX_CONCURRENCY", "8")))
_llm_slots = threading.BoundedSemaphore(LLM_MAX_CONCURRENCY)


@contextmanager
def llm_slot(cancel: Optional[threading.Event] = None) -> Iterator[None]:
    """Hold one LLM slot. With `cancel`, stop waiting (LLMCancelled) as soon as it is set."""
    if cancel is None:
        _llm_slots.acquire()
    else:
        while not _llm_slots.acquire(timeout=0.25):
            if cancel.is_set():
                raise LLMCancelled()
    try:
        yield
    finally:
        _llm_slots.release()


# Lazy-import gemini only when needed so the backend doesn't crash if
# google-genai isn't installed when OpenRouter is being used.
_gemini_client = None
_GEMINI_MODEL  = None

def _get_gemini():
    """Lazily initialise and return (gemini_client, model_name)."""
    global _gemini_client, _GEMINI_MODEL
    if _gemini_client is None:
        from app.core.gemini_client import gemini_client, GENERATION_MODEL
        _gemini_client = gemini_client
        _GEMINI_MODEL  = GENERATION_MODEL
    return _gemini_client, _GEMINI_MODEL


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def generate_text(prompt: str, model: str = "", timeout: float = 90.0) -> str:
    """
    Generate text using the best available LLM provider.

    Args:
        prompt:  The full prompt to send to the model.
        model:   Optional model override. If empty, uses OPENROUTER_MODEL or
                 GENERATION_MODEL depending on which provider is active.
        timeout: Seconds to wait for an OpenRouter reply before giving up.

    Returns:
        The generated text as a string.

    Raises:
        RuntimeError if no API key is configured.
    """
    with llm_slot():
        if OPENROUTER_API_KEY:
            return _generate_via_openrouter(prompt, model or OPENROUTER_MODEL, timeout)
        return _generate_via_gemini(prompt)


class LLMCancelled(Exception):
    """Raised when a cancellable call is stopped because nobody is waiting for it."""


def generate_text_cancellable(prompt: str, cancel: threading.Event, model: str = "", timeout: float = 90.0,
                              system: str = "", usage: Optional[Dict[str, Any]] = None) -> str:
    """
    Like generate_text, but stops as soon as `cancel` is set.

    The reply is streamed so the cancel flag can be checked between chunks;
    leaving the stream closes the connection, which tells the provider to stop
    generating. `timeout` caps the whole call, not just the wait between chunks.

    `system` goes in a separate system message, so instructions stay apart
    from untrusted text in `prompt`. If `usage` is given, it is filled with
    the provider, model and token counts when the provider reports them.

    Raises:
        LLMCancelled if `cancel` was set before the reply finished.
        httpx.TimeoutException if the reply takes longer than `timeout`.
    """
    if cancel.is_set():
        raise LLMCancelled()
    with llm_slot(cancel):
        if OPENROUTER_API_KEY:
            return _generate_via_openrouter_cancellable(prompt, model or OPENROUTER_MODEL, cancel, timeout,
                                                        system=system, usage=usage)

        chunks = []
        if usage is not None:
            usage.update(provider="gemini", model=_get_gemini()[1])
        for chunk in _generate_via_gemini_stream(prompt, system=system):
            if cancel.is_set():
                raise LLMCancelled()
            chunks.append(chunk)
        return "".join(chunks)


def generate_text_stream(prompt: str, model: str = "") -> Generator[str, None, None]:
    """
    Generate text using the best available LLM provider and stream the response.

    Args:
        prompt: The full prompt to send to the model.
        model:  Optional model override. If empty, uses OPENROUTER_MODEL or
                GENERATION_MODEL depending on which provider is active.

    Yields:
        Chunks of generated text as they become available.
    """
    with llm_slot():
        if OPENROUTER_API_KEY:
            yield from _generate_via_openrouter_stream(prompt, model or OPENROUTER_MODEL)
        else:
            yield from _generate_via_gemini_stream(prompt)


def get_active_provider() -> str:
    """Return a human-readable string describing the active LLM provider."""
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
                                         system: str = "", usage: Optional[Dict[str, Any]] = None) -> str:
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
