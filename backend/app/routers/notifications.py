"""
routers/notifications.py
========================
Slack and Discord notifications for the current workspace.

    GET    /api/py/notifications                      channels (URL masked) and the event list
    PUT    /api/py/notifications/channels/{kind}      save a webhook URL, events, on/off (owner)
    DELETE /api/py/notifications/channels/{kind}      remove it (owner)
    POST   /api/py/notifications/channels/{kind}/test send a test message now (owner)

kind is "slack" or "discord". The webhook URL is a secret: anyone holding it
can post into the channel. It is encrypted at rest (core/crypto.py) and never
returned by the API; the page shows only a short hint.
"""

import threading
import time
from typing import Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.core import crypto
from app.core.auth import AuthContext, audit, require_role
from app.core.db import transaction
from app.core.schema import notification_channels, workspaces
from app.notifications import service

router = APIRouter(prefix="/api/py/notifications", tags=["Notifications"])

Kind = Literal["slack", "discord"]
TEST_COOLDOWN_S = 10
_last_test: Dict[str, float] = {}
_last_test_lock = threading.Lock()


def _channel_out(row) -> dict:
    return {"kind": row["kind"], "url_hint": row["url_hint"], "events": list(row["events"]),
            "enabled": row["enabled"],
            "last_sent_at": row["last_sent_at"].isoformat() if row["last_sent_at"] else None,
            "last_error": row["last_error"], "updated_at": row["updated_at"].isoformat()}


def _get(conn, ctx: AuthContext, kind: str):
    return conn.execute(select(notification_channels)
                        .where(notification_channels.c.workspace_id == ctx.workspace_id,
                               notification_channels.c.kind == kind)).mappings().first()


def _require_secrets() -> None:
    if not crypto.is_configured():
        raise HTTPException(status_code=503, detail="Notifications aren't set up on the server: "
                                                    "SECRETS_ENCRYPTION_KEY is missing. See docs/setup.md.")


@router.get("")
def get_notifications(ctx: AuthContext = Depends(require_role("viewer"))) -> dict:
    with transaction() as conn:
        rows = conn.execute(select(notification_channels)
                            .where(notification_channels.c.workspace_id == ctx.workspace_id)
                            .order_by(notification_channels.c.kind)).mappings().all()
    return {
        "configured": crypto.is_configured(),
        "can_edit": ctx.has_role("owner"),
        "events": [{"key": k, "label": label, "available": available}
                   for k, (label, available) in service.EVENTS.items()],
        "channels": [_channel_out(r) for r in rows],
    }


class ChannelRequest(BaseModel):
    webhook_url: Optional[str] = Field(default=None, max_length=500)   # omit to keep the saved one
    events: Optional[List[str]] = None
    enabled: bool = True


@router.put("/channels/{kind}")
def save_channel(kind: Kind, req: ChannelRequest, ctx: AuthContext = Depends(require_role("owner"))) -> dict:
    _require_secrets()
    events = service.DEFAULT_EVENTS if req.events is None else list(dict.fromkeys(req.events))
    unknown = [e for e in events if e not in service.EVENTS or not service.EVENTS[e][1]]
    if unknown:
        raise HTTPException(status_code=400, detail=f"Unknown or unavailable events: {', '.join(unknown)}")

    values = {"events": events, "enabled": req.enabled, "updated_at": func.now()}
    url = (req.webhook_url or "").strip()
    if url:
        detected = service.detect_kind(url)
        if detected is None:
            example = "https://hooks.slack.com/services/…" if kind == "slack" else "https://discord.com/api/webhooks/…"
            raise HTTPException(status_code=400, detail=f"That isn't a {kind.capitalize()} incoming webhook URL. "
                                                        f"It should look like {example}")
        if detected != kind:
            raise HTTPException(status_code=400, detail=f"That's a {detected.capitalize()} webhook URL; "
                                                        f"add it under {detected.capitalize()} instead.")
        values.update(webhook_url_encrypted=crypto.encrypt(url), url_hint=service.url_hint(url),
                      last_error=None)

    with transaction() as conn:
        if url:
            row = conn.execute(
                pg_insert(notification_channels)
                .values(workspace_id=ctx.workspace_id, kind=kind, created_by=ctx.user_id, **values)
                .on_conflict_do_update(index_elements=["workspace_id", "kind"], set_=values)
                .returning(notification_channels)).mappings().one()
        else:
            # Changing events or on/off only: keep the saved URL
            row = conn.execute(
                update(notification_channels)
                .where(notification_channels.c.workspace_id == ctx.workspace_id, notification_channels.c.kind == kind)
                .values(**values).returning(notification_channels)).mappings().first()
            if row is None:
                raise HTTPException(status_code=400, detail="Paste the webhook URL.")
        # The URL itself never goes in the audit log
        audit(ctx, "notifications.save", "notification_channel", kind,
              {"events": events, "enabled": req.enabled, "url_changed": bool(url)}, conn=conn)
    return _channel_out(row)


@router.delete("/channels/{kind}")
def delete_channel(kind: Kind, ctx: AuthContext = Depends(require_role("owner"))) -> dict:
    with transaction() as conn:
        n = conn.execute(delete(notification_channels)
                         .where(notification_channels.c.workspace_id == ctx.workspace_id,
                                notification_channels.c.kind == kind)).rowcount
        if not n:
            raise HTTPException(status_code=404, detail="No webhook saved for this.")
        audit(ctx, "notifications.delete", "notification_channel", kind, conn=conn)
    return {"status": "deleted"}


@router.post("/channels/{kind}/test")
def test_channel(kind: Kind, ctx: AuthContext = Depends(require_role("owner"))) -> dict:
    _require_secrets()
    key = f"{ctx.workspace_id}:{kind}"
    now = time.time()
    with _last_test_lock:
        if now - _last_test.get(key, 0) < TEST_COOLDOWN_S:
            raise HTTPException(status_code=429, detail="Wait a few seconds before sending another test.")
        _last_test[key] = now
    with transaction() as conn:
        row = _get(conn, ctx, kind)
        ws_name = conn.execute(select(workspaces.c.name).where(workspaces.c.id == ctx.workspace_id)).scalar_one()
    if row is None:
        raise HTTPException(status_code=404, detail="Save a webhook URL first.")
    error = service.deliver_to_channel(dict(row), service.sample_message(kind, ws_name, ctx.name or ctx.email))
    audit(ctx, "notifications.test", "notification_channel", kind, {"ok": error is None})
    return {"ok": error is None, "error": error}
