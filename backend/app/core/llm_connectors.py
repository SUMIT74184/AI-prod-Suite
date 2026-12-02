"""
core/llm_connectors.py
======================
Calls made with a workspace's own API key (bring your own key).

    stream(cred, model, ...)   the reply's text, chunk by chunk
    list_models(cred)          the models the key can use: [{"id", "name"}]
    check_base_url(url)        normalise and check a custom endpoint's base URL

Claude goes through the official Anthropic SDK; every other provider speaks the
OpenAI chat-completions format (see core/llm_providers.py).

Errors come out the same way as the server-key path in core/llm_client.py, so
callers that already sort retryable from permanent failures keep working:
httpx.HTTPStatusError for an HTTP error (the message says which provider and
why), httpx.TimeoutException / httpx.TransportError for network trouble.

Keys never appear in logs or error messages: messages are built here from the
provider's error text with the key scrubbed out.

Custom endpoints are user-supplied URLs the server calls, so unless
LLM_ALLOW_PRIVATE_ENDPOINTS is on they must be https, and the host is resolved
before every call: every address must be public, and the connection goes to the
address that was checked, so DNS can't change in between. Redirects are not
followed.
"""

import ipaddress
import json
import logging
import os
import socket
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

import httpx

from app import config
from app.core import llm_providers
from app.core.llm_errors import LLMCancelled

logger = logging.getLogger(__name__)

MAX_MODELS = 500
CLAUDE_MAX_OUTPUT = 64_000        # streaming, so a large cap doesn't risk HTTP timeouts
CLAUDE_FALLBACK_OUTPUT = 32_000   # when the model's own output cap can't be looked up
NOT_CHAT = ("embedding", "embed", "tts", "whisper", "dall-e", "moderation", "transcribe", "image", "audio",
            "realtime", "rerank")

# Tests swap these: an httpx transport for OpenAI-compatible calls, an httpx2 client for the
# Anthropic SDK, and the DNS lookup used for custom endpoints.
_transport: Optional[httpx.BaseTransport] = None
_anthropic_http_client: Any = None


def _resolve(host: str, port: int) -> List[str]:
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(info[4][0] for info in infos))


@dataclass(frozen=True)
class Credential:
    key_id: str
    provider: str
    label: str
    api_key: str = field(repr=False)
    base_url: Optional[str] = None

    @property
    def spec(self) -> llm_providers.Provider:
        return llm_providers.PROVIDERS[self.provider]

    @property
    def name(self) -> str:
        return f"{self.spec.name} ({self.label})" if self.label != self.spec.name else self.spec.name


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------

def _scrub(text: str, cred: Credential) -> str:
    text = str(text or "")
    if cred.api_key and len(cred.api_key) >= 6:
        text = text.replace(cred.api_key, "***")
    return text[:300]


def _status_error(status: int, detail: str, cred: Credential, retry_after: Optional[str] = None) -> httpx.HTTPStatusError:
    hint = {401: " The key was rejected: check it in Settings → AI models.",
            403: " The key isn't allowed to use this model or endpoint.",
            402: " The account behind this key is out of credit.",
            404: " Check the model name in Settings → AI models.",
            429: " The provider is rate limiting this key."}.get(status, "")
    message = f"{cred.name} answered HTTP {status}: {_scrub(detail, cred) or 'no details'}.{hint}"
    request = httpx.Request("POST", "https://llm.invalid/")
    headers = {"retry-after": retry_after} if retry_after else {}
    return httpx.HTTPStatusError(message, request=request, response=httpx.Response(status, headers=headers, request=request))


def _error_detail(body: bytes) -> str:
    try:
        data = json.loads(body)
    except (ValueError, TypeError):
        return body[:300].decode("utf-8", errors="replace").strip()
    if isinstance(data, list) and data:
        data = data[0]
    if isinstance(data, dict):
        err = data.get("error", data)
        if isinstance(err, dict):
            return str(err.get("message") or err.get("type") or err)
        return str(err)
    return str(data)


# ---------------------------------------------------------------------------
# Custom endpoints
# ---------------------------------------------------------------------------

def _is_public(ip: str) -> bool:
    addr = ipaddress.ip_address(ip.split("%")[0])
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped:
        addr = addr.ipv4_mapped
    return addr.is_global and not addr.is_multicast


def check_base_url(url: str) -> str:
    """The normalised base URL of a custom endpoint. Raises ValueError with a message for the user."""
    url = (url or "").strip().rstrip("/")
    for suffix in ("/chat/completions", "/completions", "/models"):
        if url.endswith(suffix):
            url = url[: -len(suffix)].rstrip("/")
    try:
        parsed = httpx.URL(url)
    except Exception:
        raise ValueError("That isn't a valid URL.")
    if parsed.scheme not in ("http", "https") or not parsed.host:
        raise ValueError("Use a full URL such as https://example.com/v1.")
    if parsed.userinfo:
        raise ValueError("Put the key in the API key field, not in the URL.")
    if parsed.query or parsed.fragment:
        raise ValueError("The base URL can't have a query string.")
    if not config.LLM_ALLOW_PRIVATE_ENDPOINTS and parsed.scheme != "https":
        raise ValueError("Custom endpoints must use https.")
    return url


def _target(cred: Credential, path: str) -> Tuple[httpx.URL, Dict[str, str], Dict[str, Any]]:
    """(URL to request, extra headers, request extensions) for a provider path."""
    base = cred.base_url if cred.provider == "custom" else cred.spec.base_url
    if not base:
        raise RuntimeError(f"{cred.name} has no base URL. Add it again in Settings → AI models.")
    url = httpx.URL(base.rstrip("/") + path)
    if cred.provider != "custom" or config.LLM_ALLOW_PRIVATE_ENDPOINTS:
        return url, {}, {}
    if url.scheme != "https":
        raise RuntimeError("Custom endpoints must use https.")
    host = url.host
    try:
        addresses = _resolve(host, url.port or 443)
    except socket.gaierror:
        raise httpx.ConnectError(f"Couldn't find the host {host}.")
    if not addresses:
        raise httpx.ConnectError(f"Couldn't find the host {host}.")
    if not all(_is_public(a) for a in addresses):
        raise RuntimeError(f"{host} points to a private or reserved address, which custom endpoints can't use.")
    # Connect to the checked address; send the real name for the Host header and TLS
    return url.copy_with(host=addresses[0]), {"Host": url.netloc.decode("ascii")}, {"sni_hostname": host}


# ---------------------------------------------------------------------------
# OpenAI-compatible providers
# ---------------------------------------------------------------------------

def _openai_headers(cred: Credential) -> Dict[str, str]:
    headers = {"Authorization": f"Bearer {cred.api_key}", "Content-Type": "application/json"}
    if cred.provider == "openrouter":
        # OpenRouter's optional app attribution headers
        headers.update({"HTTP-Referer": os.environ.get("SITE_URL", "http://localhost:3000"),
                        "X-Title": os.environ.get("SITE_NAME", "AI Productivity Suite")})
    return headers


def _openai_stream(cred: Credential, model: str, messages: List[Dict[str, str]], timeout: float,
                   cancel: threading.Event, usage: Optional[Dict[str, Any]]) -> Iterator[str]:
    url, extra, ext = _target(cred, "/chat/completions")
    payload: Dict[str, Any] = {"model": model, "messages": messages, "stream": True}
    if cred.provider == "openai":
        payload["stream_options"] = {"include_usage": True}
    deadline = time.monotonic() + timeout
    with httpx.Client(timeout=timeout, transport=_transport, follow_redirects=False) as client:
        with client.stream("POST", url, headers={**_openai_headers(cred), **extra}, json=payload,
                           extensions=ext) as res:
            if res.status_code >= 400:
                res.read()
                raise _status_error(res.status_code, _error_detail(res.content), cred, res.headers.get("retry-after"))
            for line in res.iter_lines():
                if cancel.is_set():
                    raise LLMCancelled()
                if time.monotonic() > deadline:
                    raise httpx.ReadTimeout(f"no complete reply within {timeout:g} s")
                if not line.startswith("data:"):
                    continue
                data_str = line[5:].strip()
                if data_str == "[DONE]":
                    break
                try:
                    data = json.loads(data_str)
                except json.JSONDecodeError:
                    continue
                if data.get("error"):
                    raise RuntimeError(f"{cred.name}: {_scrub(_error_detail(data_str.encode()), cred)}")
                if usage is not None and data.get("usage"):
                    u = data["usage"]
                    usage.update(input_tokens=u.get("prompt_tokens"), output_tokens=u.get("completion_tokens"))
                    if data.get("model"):
                        usage["model"] = data["model"]
                for choice in data.get("choices") or []:
                    chunk = (choice.get("delta") or {}).get("content") or ""
                    if chunk:
                        yield chunk


def _openai_models(cred: Credential, timeout: float) -> List[Dict[str, Any]]:
    url, extra, ext = _target(cred, "/models")
    with httpx.Client(timeout=timeout, transport=_transport, follow_redirects=False) as client:
        res = client.get(url, headers={**_openai_headers(cred), **extra}, extensions=ext)
    if res.status_code >= 400:
        raise _status_error(res.status_code, _error_detail(res.content), cred, res.headers.get("retry-after"))
    try:
        data = res.json()
    except ValueError:
        raise RuntimeError(f"{cred.name} sent a model list that isn't JSON.")
    items = data.get("data") if isinstance(data, dict) else data
    out = []
    for m in items or []:
        mid = str((m.get("id") if isinstance(m, dict) else m) or "").removeprefix("models/")
        if not mid or any(word in mid.lower() for word in NOT_CHAT):
            continue
        name = (m.get("name") or m.get("display_name") or mid) if isinstance(m, dict) else mid
        out.append({"id": mid, "name": str(name).removeprefix("models/")})
    return out


# ---------------------------------------------------------------------------
# Anthropic (official SDK)
# ---------------------------------------------------------------------------

_claude_caps: Dict[Tuple[str, str], int] = {}


def _anthropic(cred: Credential, timeout: float):
    import anthropic
    # Pass the key and base URL explicitly: without them the SDK falls back to the server's
    # own environment and profiles, which must never be used for a workspace's request.
    kwargs: Dict[str, Any] = {"api_key": cred.api_key, "base_url": cred.spec.base_url,
                              "max_retries": 0, "timeout": timeout}
    if _anthropic_http_client is not None:
        kwargs["http_client"] = _anthropic_http_client
    return anthropic.Anthropic(**kwargs)


def _anthropic_errors(cred: Credential, fn: Callable[[], Any]) -> Any:
    import anthropic
    try:
        return fn()
    except anthropic.APIStatusError as exc:
        raise _status_error(exc.status_code, _error_detail(exc.response.content) or exc.message, cred,
                            exc.response.headers.get("retry-after")) from None
    except anthropic.APITimeoutError:
        raise httpx.ReadTimeout(f"{cred.name} did not answer in time.") from None
    except anthropic.APIConnectionError:
        raise httpx.ConnectError(f"Couldn't reach {cred.name}.") from None


def _claude_output_cap(cred: Credential, model: str) -> int:
    key = (cred.key_id, model)
    if key not in _claude_caps:
        try:
            info = _anthropic_errors(cred, lambda: _anthropic(cred, 15).models.retrieve(model))
            _claude_caps[key] = int(getattr(info, "max_tokens", None) or CLAUDE_FALLBACK_OUTPUT)
        except Exception as exc:
            logger.info("[llm] couldn't read the output limit of %s: %s", model, type(exc).__name__)
            return CLAUDE_FALLBACK_OUTPUT
    return min(_claude_caps[key], CLAUDE_MAX_OUTPUT)


def _anthropic_stream(cred: Credential, model: str, prompt: str, system: str, timeout: float,
                      cancel: threading.Event, usage: Optional[Dict[str, Any]]) -> Iterator[str]:
    import anthropic
    max_tokens = _claude_output_cap(cred, model)
    client = _anthropic(cred, timeout)
    params: Dict[str, Any] = {"model": model, "max_tokens": max_tokens,
                              "messages": [{"role": "user", "content": prompt}]}
    if system:
        params["system"] = system
    deadline = time.monotonic() + timeout
    try:
        with client.messages.stream(**params) as stream:
            for event in stream:
                if cancel.is_set():
                    raise LLMCancelled()
                if time.monotonic() > deadline:
                    raise httpx.ReadTimeout(f"no complete reply within {timeout:g} s")
                if event.type == "text" and event.text:
                    yield event.text
            final = stream.get_final_message()
    except anthropic.APIStatusError as exc:
        raise _status_error(exc.status_code, _error_detail(exc.response.content) or exc.message, cred,
                            exc.response.headers.get("retry-after")) from None
    except anthropic.APITimeoutError:
        raise httpx.ReadTimeout(f"{cred.name} did not answer in time.") from None
    except anthropic.APIConnectionError:
        raise httpx.ConnectError(f"Couldn't reach {cred.name}.") from None
    if usage is not None:
        usage.update(model=final.model, input_tokens=final.usage.input_tokens, output_tokens=final.usage.output_tokens)
    if final.stop_reason == "refusal":
        raise RuntimeError(f"{model} declined to answer this request.")
    if final.stop_reason == "max_tokens":
        logger.warning("[llm] %s reply hit its %d-token limit", model, max_tokens)


def _anthropic_models(cred: Credential, timeout: float) -> List[Dict[str, Any]]:
    def fetch():
        out = []
        for m in _anthropic(cred, timeout).models.list():
            cap = getattr(m, "max_tokens", None)
            if cap:
                _claude_caps[(cred.key_id, m.id)] = int(cap)
            out.append({"id": m.id, "name": getattr(m, "display_name", None) or m.id})
            if len(out) >= MAX_MODELS:
                break
        return out
    return _anthropic_errors(cred, fetch)


# ---------------------------------------------------------------------------
# Public
# ---------------------------------------------------------------------------

def stream(cred: Credential, model: str, prompt: str, *, system: str = "", timeout: float = 90.0,
           cancel: Optional[threading.Event] = None, usage: Optional[Dict[str, Any]] = None) -> Iterator[str]:
    """Stream a reply from the workspace's own key."""
    if not model:
        raise RuntimeError(f"No model is chosen for {cred.name}. Pick one in Settings → AI models.")
    cancel = cancel or threading.Event()
    if usage is not None:
        usage.update(provider=cred.provider, model=model, billed_to="workspace")
    logger.info("[llm] own key → provider=%s model=%s prompt_len=%d", cred.provider, model, len(prompt))
    if cred.spec.protocol == "anthropic":
        yield from _anthropic_stream(cred, model, prompt, system, timeout, cancel, usage)
    else:
        messages = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
        yield from _openai_stream(cred, model, messages, timeout, cancel, usage)


def list_models(cred: Credential, timeout: float = 15.0) -> List[Dict[str, Any]]:
    """The models this key can use, sorted by id. Raises like stream() does."""
    models = (_anthropic_models if cred.spec.protocol == "anthropic" else _openai_models)(cred, timeout)
    if cred.spec.protocol != "anthropic":
        models.sort(key=lambda m: m["id"])
    return models[:MAX_MODELS]
