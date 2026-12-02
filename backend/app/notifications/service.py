"""
notifications/service.py
========================
Sends workspace events to the Slack and Discord incoming webhooks a workspace
has saved (see routers/notifications.py).

    notify(workspace_id, "pr_review.completed", Message(...))

notify() never raises and never blocks the caller: delivery happens on a small
thread pool, and the outcome is recorded on the channel (last_sent_at or
last_error) so the Settings page can show it.

Only https://hooks.slack.com/services/... and https://discord.com/api/webhooks/...
URLs are accepted, so a saved URL can't be used to make the server call
anything else. Text from users or GitHub (PR titles, research queries, names)
is escaped so it can't ping @channel / @everyone or forge links.
"""

import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple
from urllib.parse import urlsplit

import httpx
from sqlalchemy import func, select, update

from app import config
from app.core import crypto
from app.core.db import transaction
from app.core.schema import notification_channels

logger = logging.getLogger(__name__)

# key -> (label, available). Unavailable events are listed so the UI can show them as coming soon.
EVENTS: Dict[str, Tuple[str, bool]] = {
    "pr_review.completed": ("A pull request review is posted on GitHub", True),
    "web_research.completed": ("A web research report finishes", True),
    "workflow_run.finished": ("A published workflow's run ends", True),
}
# Preselected when a channel is first saved
DEFAULT_EVENTS = ["pr_review.completed", "web_research.completed"]

_SLACK = re.compile(r"^https://hooks\.slack\.com/services/[A-Za-z0-9]+/[A-Za-z0-9]+/[A-Za-z0-9]+$")
_DISCORD = re.compile(r"^https://(?:(?:ptb|canary)\.)?discord(?:app)?\.com/api(?:/v\d+)?/webhooks/\d+/[A-Za-z0-9_-]+$")

TIMEOUT_S = 10
MAX_RETRY_AFTER_S = 5
TONES = {"good": 0x34D399, "warn": 0xF59E0B, "bad": 0xF87171, "info": 0xFF7A17}

_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="notify")


def _run_in_background(fn, *args) -> None:
    """Tests replace this to run deliveries inline."""
    _executor.submit(fn, *args)


# ---------------------------------------------------------------------------
# Webhook URLs
# ---------------------------------------------------------------------------

def detect_kind(url: str) -> Optional[str]:
    if _SLACK.match(url):
        return "slack"
    if _DISCORD.match(url):
        return "discord"
    return None


def url_hint(url: str) -> str:
    """A recognisable but useless-to-an-attacker form of the URL."""
    parts = urlsplit(url)
    return f"{parts.hostname}/…{parts.path[-4:]}"


# ---------------------------------------------------------------------------
# Messages
# ---------------------------------------------------------------------------

@dataclass
class Message:
    title: str
    text: str = ""
    url: Optional[str] = None
    fields: List[Tuple[str, str]] = field(default_factory=list)
    tone: str = "info"


def _slack_escape(s: str) -> str:
    # Slack treats <...> as links and mentions (<!channel>, <@U123>); escaping them makes them plain text
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _clip(s: str, n: int) -> str:
    s = str(s)
    return s if len(s) <= n else s[: n - 1] + "…"


def slack_payload(msg: Message) -> dict:
    title = _slack_escape(_clip(msg.title, 200))
    head = f"*<{msg.url}|{title}>*" if msg.url else f"*{title}*"
    lines = [head]
    if msg.text:
        lines.append(_slack_escape(_clip(msg.text, 1500)))
    if msg.fields:
        lines.append("  ·  ".join(f"*{_slack_escape(k)}:* {_slack_escape(_clip(v, 200))}" for k, v in msg.fields))
    text = "\n".join(lines)
    return {"text": text, "unfurl_links": False, "unfurl_media": False}


def discord_payload(msg: Message) -> dict:
    embed = {"title": _clip(msg.title, 256), "color": TONES.get(msg.tone, TONES["info"])}
    if msg.url:
        embed["url"] = msg.url
    if msg.text:
        embed["description"] = _clip(msg.text, 2000)
    if msg.fields:
        embed["fields"] = [{"name": _clip(k, 256), "value": _clip(v, 1024) or "—", "inline": True}
                           for k, v in msg.fields[:25]]
    # parse: [] means nothing in the message can ping anyone, whatever the text says
    return {"username": config.SITE_NAME[:80], "embeds": [embed], "allowed_mentions": {"parse": []}}


# ---------------------------------------------------------------------------
# Delivery
# ---------------------------------------------------------------------------

def _post(url: str, payload: dict) -> httpx.Response:
    return httpx.post(url, json=payload, timeout=TIMEOUT_S, follow_redirects=False)


def send(kind: str, url: str, msg: Message) -> Optional[str]:
    """Deliver one message. Returns None on success, or a short reason a person can act on."""
    if detect_kind(url) != kind:
        return "The saved webhook URL is not valid. Paste it again."
    payload = slack_payload(msg) if kind == "slack" else discord_payload(msg)
    name = "Slack" if kind == "slack" else "Discord"
    for attempt in (1, 2):
        try:
            res = _post(url, payload)
        except httpx.HTTPError as exc:
            logger.warning("%s webhook unreachable: %s", name, type(exc).__name__)
            if attempt == 1:
                continue
            return f"Couldn't reach {name}. Try again in a moment."
        if res.status_code < 300:
            return None
        if res.status_code == 429 and attempt == 1:
            try:
                wait = float(res.headers.get("retry-after", "1"))
            except ValueError:
                wait = 1.0
            if wait <= MAX_RETRY_AFTER_S:
                time.sleep(max(wait, 0.1))
                continue
            return f"{name} is rate limiting this webhook. Try again later."
        if res.status_code >= 500 and attempt == 1:
            continue
        if res.status_code in (401, 403, 404, 410):
            return f"{name} rejected the webhook URL ({res.status_code}). It may have been deleted; paste a new one."
        return f"{name} answered {res.status_code}: {_clip(res.text.strip(), 160) or 'no details'}"
    return f"{name} didn't accept the message."


def _record(channel_id: str, error: Optional[str]) -> None:
    values = {"last_error": error}
    if error is None:
        values["last_sent_at"] = func.now()
    with transaction() as conn:
        conn.execute(update(notification_channels).where(notification_channels.c.id == channel_id).values(**values))


def deliver_to_channel(channel: dict, msg: Message) -> Optional[str]:
    """Send to one saved channel row and record the outcome. Returns the error, if any."""
    url = crypto.decrypt(channel["webhook_url_encrypted"])
    error = "The webhook URL can't be decrypted (the server's key changed). Paste it again." if url is None \
        else send(channel["kind"], url, msg)
    try:
        _record(str(channel["id"]), error)
    except Exception as exc:
        logger.error("Could not record notification result: %s", exc)
    return error


def _deliver(workspace_id: str, event: str, msg: Message) -> None:
    try:
        with transaction() as conn:
            channels = conn.execute(
                select(notification_channels)
                .where(notification_channels.c.workspace_id == workspace_id,
                       notification_channels.c.enabled.is_(True),
                       notification_channels.c.events.contains([event]))).mappings().all()
        for ch in channels:
            error = deliver_to_channel(dict(ch), msg)
            if error:
                logger.warning("Notification %s to %s failed for workspace %s: %s", event, ch["kind"], workspace_id, error)
    except Exception:
        logger.exception("Notification %s failed for workspace %s", event, workspace_id)


def notify(workspace_id: str, event: str, msg: Message) -> None:
    """Queue `msg` for every enabled channel in the workspace subscribed to `event`. Never raises."""
    if event not in EVENTS:
        logger.error("Unknown notification event %s", event)
        return
    if not crypto.is_configured():
        return
    try:
        _run_in_background(_deliver, str(workspace_id), event, msg)
    except Exception:
        logger.exception("Could not queue notification %s", event)


# ---------------------------------------------------------------------------
# The events
# ---------------------------------------------------------------------------

def _app_url(path: str) -> str:
    return config.SITE_URL.rstrip("/") + path


def pr_review_posted(workspace_id: str, repo: str, number: int, title: Optional[str], health_score: Optional[int],
                     findings: List[dict], review_url: Optional[str], pr_url: Optional[str]) -> None:
    counts: Dict[str, int] = {}
    for f in findings:
        counts[f.get("severity", "medium")] = counts.get(f.get("severity", "medium"), 0) + 1
    breakdown = ", ".join(f"{counts[s]} {s}" for s in ("critical", "high", "medium", "low") if counts.get(s))
    tone = "bad" if counts.get("critical") or counts.get("high") else ("warn" if findings else "good")
    fields = [("Health score", f"{health_score}/100" if health_score is not None else "—"),
              ("Findings", f"{len(findings)}" + (f" ({breakdown})" if breakdown else ""))]
    notify(workspace_id, "pr_review.completed", Message(
        title=f"Review posted on {repo}#{number}",
        text=title or "", url=review_url or pr_url, fields=fields, tone=tone))


def web_research_finished(workspace_id: str, query: str, sources: int, by: Optional[str],
                          session_id: Optional[str]) -> None:
    fields = [("Sources", str(sources))]
    if by:
        fields.append(("Requested by", by))
    url = _app_url(f"/modules/web-research-agent?sessionId={session_id}") if session_id else None
    notify(workspace_id, "web_research.completed", Message(
        title="Web research report ready", text=query, url=url, fields=fields, tone="good"))


def workflow_run_finished(workspace_id: str, workflow: str, succeeded: bool, detail: str = "",
                          url: Optional[str] = None) -> None:
    """A run of a published workflow succeeded or failed (test runs from the editor don't notify)."""
    notify(workspace_id, "workflow_run.finished", Message(
        title=f"Workflow {'finished' if succeeded else 'failed'}: {workflow}", text=detail, url=url,
        tone="good" if succeeded else "bad"))


def sample_message(kind: str, workspace_name: str, by: Optional[str]) -> Message:
    return Message(
        title=f"Test message from {config.SITE_NAME}",
        text=f"Notifications for the workspace \"{workspace_name}\" will arrive here.",
        fields=[("Sent by", by)] if by else [], url=_app_url("/modules/settings?tab=notifications"), tone="info")
