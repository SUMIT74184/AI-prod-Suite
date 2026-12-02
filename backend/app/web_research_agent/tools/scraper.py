"""
tools/scraper.py
================
Fetches pages and PDFs and extracts their readable text.

    HTML  → trafilatura (main content, tables, date/author metadata);
            BeautifulSoup fallback when trafilatura isn't installed or finds nothing
    PDF   → PyMuPDF (papers, reports, filings); arXiv abs pages are fetched as PDF
    other → plain text / JSON as-is; images, video, archives are skipped

Pages are fetched in parallel with a per-page timeout and a size cap, and the
results are cached for 30 minutes. URLs that resolve to private, loopback or
link-local addresses are refused (search results and pasted links are
untrusted, and the server must not be steered into its own network).
"""

import ipaddress
import logging
import re
import socket
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from concurrent.futures import TimeoutError as FuturesTimeout
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional
from urllib.parse import urljoin, urlparse

import httpx

from app.web_research_agent.config import FETCH_CONCURRENCY, MAX_PAGE_CHARS, PAGE_FETCH_TIMEOUT
from app.web_research_agent.state import site_of
from app.web_research_agent.tools.common import TTLCache, USER_AGENT, arxiv_id

logger = logging.getLogger(__name__)

MAX_HTML_BYTES = 6 * 1024 * 1024
MAX_PDF_BYTES = 30 * 1024 * 1024
MAX_PDF_PAGES = 60
MAX_REDIRECTS = 5

_cache = TTLCache(maxsize=256, ttl=1800)


@dataclass
class FetchedPage:
    url: str                     # the URL that was asked for
    final_url: str = ""
    title: str = ""
    text: str = ""
    kind: str = "web"            # web | pdf
    published: str = ""
    authors: List[str] = field(default_factory=list)
    site: str = ""
    error: str = ""

    @property
    def word_count(self) -> int:
        return len(self.text.split())

    @property
    def ok(self) -> bool:
        return not self.error and bool(self.text)


class BlockedURL(Exception):
    pass


def _check_public(url: str) -> None:
    """Refuse non-HTTP(S) URLs and hosts that resolve to non-public addresses."""
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise BlockedURL(f"unsupported URL: {url[:80]}")
    try:
        infos = socket.getaddrinfo(p.hostname, p.port or (443 if p.scheme == "https" else 80),
                                   proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise BlockedURL(f"cannot resolve {p.hostname}") from exc
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global:
            raise BlockedURL(f"{p.hostname} resolves to a non-public address")


def _download(client: httpx.Client, url: str):
    """GET with manual redirects (each hop re-checked) and a size cap → (final_url, ctype, body, encoding)."""
    current = url
    for _ in range(MAX_REDIRECTS + 1):
        _check_public(current)
        with client.stream("GET", current) as resp:
            if resp.is_redirect:
                current = urljoin(current, resp.headers.get("location", ""))
                continue
            resp.raise_for_status()
            ctype = resp.headers.get("content-type", "").lower()
            is_pdf = "pdf" in ctype or (current.lower().endswith(".pdf") and "html" not in ctype)
            if not is_pdf and ctype and not any(t in ctype for t in ("html", "xml", "text", "json")):
                raise UnsupportedContent(ctype[:40])
            limit = MAX_PDF_BYTES if is_pdf else MAX_HTML_BYTES
            chunks, size = [], 0
            for chunk in resp.iter_bytes():
                size += len(chunk)
                if size > limit:
                    break   # keep what we have; long pages still have their start
                chunks.append(chunk)
            return current, ("application/pdf" if is_pdf else ctype), b"".join(chunks), resp.encoding or "utf-8"
    raise BlockedURL("too many redirects")


class UnsupportedContent(Exception):
    pass


_REFRESH = re.compile(r'<meta[^>]+http-equiv=["\']?refresh["\']?[^>]*content=["\'][^"\']*url=([^"\'>\s]+)', re.I)
_JS_REDIRECT = re.compile(r'(?:window\.)?location(?:\.href)?\s*=\s*["\']([^"\']+)["\']', re.I)


def _parse(final_url: str, ctype: str, body: bytes, encoding: str) -> FetchedPage:
    if "pdf" in ctype:
        return _extract_pdf(body)
    text = body.decode(encoding, errors="replace")
    if "html" in ctype or "xml" in ctype or not ctype:
        return _extract_html(text, final_url)
    return FetchedPage(url=final_url, text=text)


def _arxiv_meta(client: httpx.Client, aid: str) -> dict:
    """Title, authors, date and abstract from an arXiv abstract page (best effort)."""
    try:
        _, _, body, enc = _download(client, f"https://arxiv.org/abs/{aid}")
    except Exception:
        return {}
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(body.decode(enc, errors="replace"), "lxml")

    def metas(name: str) -> list:
        return [m.get("content", "").strip() for m in soup.find_all("meta", attrs={"name": name}) if m.get("content")]

    return {
        "title": (metas("citation_title") or [""])[0],
        "authors": metas("citation_author")[:12],
        "published": ((metas("citation_date") or metas("citation_online_date") or [""])[0]).replace("/", "-"),
        "abstract": (metas("citation_abstract") or [""])[0],
    }


def _fetch_url(url: str) -> FetchedPage:
    headers = {"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml,application/pdf;q=0.9,*/*;q=0.5",
               "Accept-Language": "en;q=0.9,*;q=0.5"}
    aid = arxiv_id(url)
    with httpx.Client(timeout=PAGE_FETCH_TIMEOUT, headers=headers, follow_redirects=False) as client:
        meta = _arxiv_meta(client, aid) if aid else {}
        # arXiv abstract pages hold only the abstract; the PDF has the paper
        target = f"https://arxiv.org/pdf/{aid}" if aid else url
        try:
            final, ctype, body, enc = _download(client, target)
            page = _parse(final, ctype, body, enc)
            # Redirect stubs ("Redirecting…" pages using meta refresh or JavaScript)
            if "html" in ctype and page.word_count < 60:
                html = body.decode(enc, errors="replace")[:20000]
                m = _REFRESH.search(html) or _JS_REDIRECT.search(html)
                if m:
                    final, ctype, body, enc = _download(client, urljoin(final, m.group(1)))
                    page = _parse(final, ctype, body, enc)
        except UnsupportedContent as exc:
            return FetchedPage(url=url, error=f"unsupported content type {exc}")
        except Exception:
            if not meta.get("abstract"):
                raise
            # PDF unavailable: the abstract is still real evidence
            final, page = target, FetchedPage(url=url, text=f"Abstract: {meta['abstract']}")

    if meta:
        page.title = meta.get("title") or page.title
        page.authors = meta.get("authors") or page.authors
        page.published = meta.get("published") or page.published
    page.url, page.final_url = url, final
    page.site = site_of(url)
    page.text = _tidy(page.text)[:MAX_PAGE_CHARS]
    page.title = (page.title or "").strip() or site_of(url) or url
    return page


def _tidy(text: str) -> str:
    text = text.replace("\r", "")
    text = re.sub(r"[ \t ]+", " ", text)
    text = re.sub(r"\n\s*\n\s*\n+", "\n\n", text)
    return text.strip()


def _extract_pdf(data: bytes) -> FetchedPage:
    import fitz  # PyMuPDF

    with fitz.open(stream=data, filetype="pdf") as doc:
        meta = doc.metadata or {}
        parts = []
        total = 0
        for i, pdf_page in enumerate(doc):
            if i >= MAX_PDF_PAGES or total > MAX_PAGE_CHARS:
                break
            t = pdf_page.get_text("text")
            parts.append(t)
            total += len(t)
        text = "\n".join(parts)
    title = (meta.get("title") or "").strip()
    if not title or len(title) < 6 or title.lower().startswith(("microsoft word", "untitled")):
        title = _pdf_title_guess(text)
    # Re-join words hyphenated across line breaks, then unwrap hard line breaks
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)
    text = re.sub(r"(?<![.\n:])\n(?!\n)", " ", text)
    authors = [a.strip() for a in re.split(r"[;,]| and ", meta.get("author") or "") if a.strip()][:8]
    return FetchedPage(url="", title=title, text=text, kind="pdf", authors=authors,
                       published=(meta.get("creationDate") or "")[2:10])


_BOILERPLATE = re.compile(r"permission|copyright|licen[cs]e|arxiv|preprint|proceedings|conference|journal|"
                          r"doi|http|@|vol\.|pp\.|page \d|^\d+$", re.I)


def _pdf_title_guess(text: str) -> str:
    """First line on page one that looks like a title rather than a notice, header or author line."""
    for line in text.split("\n")[:40]:
        line = line.strip()
        words = line.split()
        if 3 <= len(words) <= 25 and len(line) <= 200 and not _BOILERPLATE.search(line) and not line.endswith("."):
            return line
    return ""


def _extract_html(html: str, url: str) -> FetchedPage:
    try:
        import trafilatura
    except ImportError:
        trafilatura = None

    if trafilatura is not None:
        try:
            text = trafilatura.extract(html, url=url, include_tables=True, include_comments=False,
                                       include_links=False, favor_recall=True, deduplicate=True) or ""
            meta = trafilatura.extract_metadata(html, default_url=url)
        except Exception as exc:  # malformed markup
            logger.debug("trafilatura failed on %s: %s", url, exc)
            text, meta = "", None
        if len(text.split()) >= 60:
            return FetchedPage(
                url=url, text=text, title=(meta.title if meta else "") or _html_title(html),
                published=(meta.date if meta else "") or "",
                authors=[a.strip() for a in re.split(r";", (meta.author if meta else "") or "") if a.strip()][:6],
            )
    return _extract_html_bs4(html, url)


def _html_title(html: str) -> str:
    m = re.search(r"<title[^>]*>(.*?)</title>", html, re.S | re.I)
    return re.sub(r"\s+", " ", m.group(1)).strip() if m else ""


def _extract_html_bs4(html: str, url: str) -> FetchedPage:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "lxml")
    title = soup.title.get_text(strip=True) if soup.title else ""
    published = ""
    for attr in ("article:published_time", "og:published_time", "date", "dc.date"):
        tag = soup.find("meta", attrs={"property": attr}) or soup.find("meta", attrs={"name": attr})
        if tag and tag.get("content"):
            published = tag["content"][:10]
            break
    for tag in soup(["script", "style", "noscript", "nav", "header", "footer", "aside", "form",
                     "iframe", "svg", "button"]):
        tag.decompose()
    # Prefer the main content container when the page has one
    root = soup.find("article") or soup.find("main") or soup.find(attrs={"role": "main"}) or soup.body or soup
    text = root.get_text(separator="\n", strip=True)
    return FetchedPage(url=url, title=title, text=text, published=published)


def fetch_page(url: str) -> FetchedPage:
    """Fetch one URL. Never raises: failures come back with `error` set."""
    hit = _cache.get(url)
    if hit is not None:
        return hit
    try:
        page = _fetch_url(url)
    except BlockedURL as exc:
        page = FetchedPage(url=url, error=str(exc))
    except httpx.HTTPStatusError as exc:
        page = FetchedPage(url=url, error=f"HTTP {exc.response.status_code}")
    except Exception as exc:
        page = FetchedPage(url=url, error=type(exc).__name__)
    if page.error:
        logger.info("Fetch failed %s: %s", url, page.error)
    else:
        logger.info("Fetched %s — %d words (%s)", url, page.word_count, page.kind)
        _cache.put(url, page)
    return page


def fetch_many(urls: List[str], on_done: Optional[Callable[[FetchedPage], None]] = None,
               deadline: float = 40.0) -> Dict[str, FetchedPage]:
    """
    Fetch URLs in parallel. `on_done` is called as each page finishes (for live
    progress). Pages still running at `deadline` seconds are given up on.
    """
    out: Dict[str, FetchedPage] = {}
    if not urls:
        return out
    pool = ThreadPoolExecutor(max_workers=max(1, min(FETCH_CONCURRENCY, len(urls))))
    start = time.monotonic()
    try:
        futures = {pool.submit(fetch_page, u): u for u in urls}
        try:
            for fut in as_completed(futures, timeout=deadline):
                page = fut.result()
                out[futures[fut]] = page
                if on_done:
                    on_done(page)
        except FuturesTimeout:
            logger.warning("fetch_many: %d pages still running after %.0fs; skipping them",
                           len(urls) - len(out), time.monotonic() - start)
        for u in urls:
            out.setdefault(u, FetchedPage(url=u, error="timed out"))
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    return out


def fetch_page_content(url: str) -> FetchedPage:
    """Backwards-compatible name for fetch_page."""
    return fetch_page(url)


def clear_cache() -> None:
    _cache.clear()
