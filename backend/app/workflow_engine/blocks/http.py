"""
The HTTP block: call another service.

Workflows are written by users, so this block must not become a way to reach
the server's own network. Only http and https are allowed; the host is
resolved and every address must be public (no private, loopback, link-local,
shared or reserved ranges); the connection goes to the address that was
checked, so DNS can't change between the check and the call; and redirects
are followed by hand, with the same check on each hop.
"""

import asyncio
import ipaddress
import json
import socket
from typing import Any, Dict, List, Literal, Optional

import httpx
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.workflow_engine.registry import Block, BlockError, StepContext, register

MAX_RESPONSE_BYTES = 1_000_000
MAX_REDIRECTS = 3
FORBIDDEN_HEADERS = {"host", "content-length", "transfer-encoding", "connection", "upgrade"}
KEEP_RESPONSE_HEADERS = ("content-type", "location", "retry-after", "etag", "x-request-id")

# Tests swap these: a fake DNS answer and an httpx.MockTransport
_transport: Optional[httpx.AsyncBaseTransport] = None


async def _resolve_host(host: str, port: int) -> List[str]:
    infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(info[4][0] for info in infos))


def is_public(ip: str) -> bool:
    addr = ipaddress.ip_address(ip.split("%")[0])
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped:
        addr = addr.ipv4_mapped
    return addr.is_global and not addr.is_multicast


async def check_url(url: str) -> tuple:
    """(parsed URL, the public address to connect to). Raises BlockError if the URL isn't allowed."""
    try:
        parsed = httpx.URL(url)
    except Exception:
        raise BlockError(f"'{url[:200]}' isn't a valid URL.")
    if parsed.scheme not in ("http", "https"):
        raise BlockError("Only http and https URLs are allowed.")
    host = parsed.host
    if not host:
        raise BlockError("The URL has no host.")
    if parsed.userinfo:
        raise BlockError("Put credentials in a header, not in the URL.")
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        addresses = await _resolve_host(host, port)
    except socket.gaierror:
        raise BlockError(f"Couldn't find the host {host}.", retryable=True)
    if not addresses:
        raise BlockError(f"Couldn't find the host {host}.", retryable=True)
    if not all(is_public(a) for a in addresses):
        raise BlockError(f"{host} points to a private or reserved address, which workflows can't call.")
    return parsed, addresses[0]


class HTTPConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    method: Literal["GET", "POST", "PUT", "PATCH", "DELETE"] = "POST"
    url: str = Field(default="https://", max_length=4000, title="URL",
                     json_schema_extra={"template": True, "secrets": True})
    headers: Dict[str, str] = Field(default_factory=dict, title="Headers",
                                    description="e.g. Authorization → Bearer {{secrets.API_TOKEN}}",
                                    json_schema_extra={"template": True, "secrets": True})
    body: Any = Field(default=None, title="Body", description="JSON, or text. Templates allowed",
                      json_schema_extra={"ui": "json", "template": True, "secrets": True})
    timeout_s: int = Field(default=30, ge=1, le=60, title="Timeout (seconds)")

    @field_validator("headers", mode="before")
    @classmethod
    def _header_values_as_text(cls, v: Any) -> Any:
        if isinstance(v, dict):
            return {str(k): (val if isinstance(val, str) else json.dumps(val)) for k, val in v.items()}
        return v

    @field_validator("headers")
    @classmethod
    def _allowed_headers(cls, v: Dict[str, str]) -> Dict[str, str]:
        bad = [k for k in v if k.lower() in FORBIDDEN_HEADERS]
        if bad:
            raise ValueError(f"These headers are set automatically: {', '.join(bad)}")
        return v


def _summarise(res: httpx.Response, body: bytes) -> Dict[str, Any]:
    ctype = res.headers.get("content-type", "")
    text = body.decode(res.encoding or "utf-8", errors="replace")
    parsed: Any = text
    if "json" in ctype:
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            pass
    return {"status": res.status_code,
            "headers": {k: res.headers[k] for k in KEEP_RESPONSE_HEADERS if k in res.headers},
            "body": parsed}


@register
class HTTPRequest(Block):
    type = "action.http_request"
    kind = "action"
    name = "HTTP request"
    description = "Call an API or post to a webhook"
    icon = "globe"
    Config = HTTPConfig
    side_effects = True
    default_attempts = 2
    default_timeout_s = 60
    output_schema = {"type": "object", "properties": {
        "status": {"type": "integer"}, "headers": {"type": "object"}, "body": {}}}

    async def run(self, ctx: StepContext, config: HTTPConfig) -> Dict[str, Any]:
        method, url, body = config.method, config.url, config.body
        headers = dict(config.headers)
        if method != "GET" and not any(k.lower() == "idempotency-key" for k in headers):
            # Same key on retries and after a crash, so the receiver can drop duplicates
            headers["Idempotency-Key"] = f"{ctx.run_id}:{ctx.node_id}"

        async with httpx.AsyncClient(transport=_transport, timeout=config.timeout_s,
                                     follow_redirects=False) as client:
            for _hop in range(MAX_REDIRECTS + 1):
                parsed, ip = await check_url(url)
                target = parsed.copy_with(host=ip)
                send_headers = {**headers, "Host": parsed.netloc.decode("ascii")}
                kwargs: Dict[str, Any] = {"headers": send_headers}
                if body is not None and method != "GET":
                    if isinstance(body, (dict, list)):
                        kwargs["json"] = body
                    else:
                        kwargs["content"] = str(body).encode()
                        if not any(k.lower() == "content-type" for k in headers):
                            send_headers["Content-Type"] = "text/plain; charset=utf-8"
                if parsed.scheme == "https":
                    kwargs["extensions"] = {"sni_hostname": parsed.host}
                try:
                    async with client.stream(method, target, **kwargs) as res:
                        chunks, size = [], 0
                        async for chunk in res.aiter_bytes():
                            size += len(chunk)
                            if size > MAX_RESPONSE_BYTES:
                                raise BlockError("The response is larger than 1 MB.")
                            chunks.append(chunk)
                        data = b"".join(chunks)
                except httpx.TimeoutException:
                    raise BlockError(f"No answer from {parsed.host} within {config.timeout_s} s.", retryable=True)
                except httpx.TransportError as exc:
                    raise BlockError(f"Couldn't connect to {parsed.host}: {exc}", retryable=True)

                if res.status_code in (301, 302, 303, 307, 308) and "location" in res.headers:
                    url = str(parsed.join(res.headers["location"]))
                    if res.status_code == 303 or (res.status_code in (301, 302) and method != "GET"):
                        method, body = "GET", None
                    continue
                out = _summarise(res, data)
                if res.status_code >= 400:
                    snippet = data[:200].decode("utf-8", errors="replace")
                    raise BlockError(f"HTTP {res.status_code} from {parsed.host}: {snippet}",
                                     retryable=res.status_code in (408, 425, 429) or res.status_code >= 500)
                return out
        raise BlockError(f"More than {MAX_REDIRECTS} redirects.")
