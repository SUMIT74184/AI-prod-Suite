"""
tools/common.py
===============
Small pieces shared by the search and fetch tools: a TTL cache, a circuit
breaker for flaky providers, and URL normalisation.
"""

import os
import re
import threading
import time
from collections import OrderedDict
from typing import Any, Callable, Dict, Hashable, Optional, Tuple
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

# An honest bot user agent: several large sites (e.g. Wikipedia) refuse clients
# that pretend to be a browser but accept identified bots.
_SITE = os.environ.get("SITE_URL", "")
USER_AGENT = os.environ.get("WEB_RESEARCH_USER_AGENT") or (
    "ResearchAgent/2.0 (AI research assistant; "
    + (f"+{_SITE}" if _SITE and "localhost" not in _SITE else "+https://example.invalid/research-agent")
    + ") python-httpx"
)


class TTLCache:
    """Thread-safe LRU cache whose entries expire after `ttl` seconds."""

    def __init__(self, maxsize: int = 256, ttl: float = 900.0):
        self.maxsize, self.ttl = maxsize, ttl
        self._data: "OrderedDict[Hashable, Tuple[float, Any]]" = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: Hashable) -> Optional[Any]:
        with self._lock:
            item = self._data.get(key)
            if item is None:
                return None
            expires, value = item
            if expires < time.monotonic():
                del self._data[key]
                return None
            self._data.move_to_end(key)
            return value

    def put(self, key: Hashable, value: Any) -> None:
        with self._lock:
            self._data[key] = (time.monotonic() + self.ttl, value)
            self._data.move_to_end(key)
            while len(self._data) > self.maxsize:
                self._data.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._data.clear()


class CircuitBreaker:
    """
    Skips a provider for `cooldown` seconds after `threshold` failures in a row.

    Free search scrapers get rate-limited or blocked without warning; without a
    breaker every query would wait for the blocked engine to time out first.
    """

    def __init__(self, threshold: int = 2, cooldown: float = 120.0):
        self.threshold, self.cooldown = threshold, cooldown
        self._failures: Dict[str, int] = {}
        self._open_until: Dict[str, float] = {}
        self._lock = threading.Lock()

    def available(self, name: str) -> bool:
        with self._lock:
            return self._open_until.get(name, 0.0) <= time.monotonic()

    def success(self, name: str) -> None:
        with self._lock:
            self._failures[name] = 0
            self._open_until.pop(name, None)

    def failure(self, name: str) -> None:
        with self._lock:
            n = self._failures.get(name, 0) + 1
            self._failures[name] = n
            if n >= self.threshold:
                self._open_until[name] = time.monotonic() + self.cooldown
                self._failures[name] = 0

    def reset(self) -> None:
        with self._lock:
            self._failures.clear()
            self._open_until.clear()


breaker = CircuitBreaker()

_TRACKING = re.compile(r"^(utm_|fbclid$|gclid$|mc_cid$|mc_eid$|ref$|ref_src$|igshid$)")
_ARXIV = re.compile(r"^/(?:abs|pdf|html)/([^/?#]+?)(?:v\d+)?(?:\.pdf)?/?$")


def arxiv_id(url: str) -> Optional[str]:
    """The arXiv identifier in an arxiv.org abs/pdf/html URL, without version."""
    p = urlparse(url)
    if not p.netloc.lower().endswith("arxiv.org"):
        return None
    m = _ARXIV.match(p.path)
    return m.group(1) if m else None


def canonical_url(url: str) -> str:
    """A normalised form used to spot the same page behind different URLs."""
    try:
        p = urlparse(url.strip())
    except ValueError:
        return url
    aid = arxiv_id(url)
    if aid:
        return f"https://arxiv.org/abs/{aid}"
    query = urlencode([(k, v) for k, v in parse_qsl(p.query) if not _TRACKING.match(k.lower())])
    host = p.netloc.lower().removeprefix("www.")
    path = p.path.rstrip("/") or "/"
    return urlunparse(("https", host, path, "", query, ""))


def domain_matches(host: str, domains) -> bool:
    host = host.lower().removeprefix("www.")
    return any(host == d or host.endswith("." + d) for d in domains)


def timed(fn: Callable, *args, **kwargs) -> Tuple[Any, float]:
    t = time.monotonic()
    out = fn(*args, **kwargs)
    return out, time.monotonic() - t
