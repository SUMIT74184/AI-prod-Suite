"""Slack / Discord notifications: saving the webhook as a secret, test messages, and event delivery."""

import httpx
import pytest
from sqlalchemy import select

from app import config
from app.core import crypto
from app.core.db import transaction
from app.core.schema import audit_events, notification_channels
from app.notifications import service
from tests.test_workspaces import join, make_team

SLACK = "https://hooks.slack.com/services/T0ABCDEF/B0GHIJKL/abcdefghijklmnopqrstwxyz"
DISCORD = "https://discord.com/api/webhooks/123456789012345678/abcDEF_ghi-JKL"


class _Calls(list):
    """Captured (url, payload) posts; set .status to make the fake webhook answer differently."""
    status = 200


@pytest.fixture
def sent(monkeypatch):
    """Capture webhook posts instead of calling Slack/Discord, and deliver inline."""
    calls = _Calls()

    def fake_post(url, payload):
        calls.append((url, payload))
        return httpx.Response(calls.status, text="ok" if calls.status < 300 else "no_service",
                              request=httpx.Request("POST", url))

    monkeypatch.setattr(service, "_post", fake_post)
    monkeypatch.setattr(service, "_run_in_background", lambda fn, *a: fn(*a))
    from app.routers import notifications
    notifications._last_test.clear()
    return calls


def save(user, kind="slack", url=SLACK, workspace=None, **kw):
    return user.request("PUT", f"/api/py/notifications/channels/{kind}", workspace=workspace,
                        json={"webhook_url": url, **kw})


# ---------------------------------------------------------------------------
# Saving
# ---------------------------------------------------------------------------

def test_webhook_url_is_encrypted_and_never_returned(alice):
    res = save(alice)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["kind"] == "slack" and body["url_hint"] == "hooks.slack.com/…wxyz"
    assert body["events"] == ["pr_review.completed", "web_research.completed"]

    listed = alice.get("/api/py/notifications").json()
    assert SLACK not in str(listed) and listed["configured"] is True and listed["can_edit"] is True
    with transaction() as conn:
        stored = conn.execute(select(notification_channels.c.webhook_url_encrypted)).scalar_one()
        audit = str(conn.execute(select(audit_events.c.details)
                                 .where(audit_events.c.action == "notifications.save")).scalar_one())
    assert "hooks.slack.com" not in stored and crypto.decrypt(stored) == SLACK
    assert "hooks.slack.com" not in audit


@pytest.mark.parametrize("kind,url", [
    ("slack", "https://example.com/hook"),
    ("slack", "http://hooks.slack.com/services/T/B/x"),                       # not https
    ("slack", "https://hooks.slack.com.evil.com/services/T0/B0/x"),           # look-alike host
    ("slack", "https://hooks.slack.com/services/T0/B0/x?redirect=http://10.0.0.1"),
    ("discord", "https://discord.com/api/webhooks/abc/def"),                  # id must be numeric
    ("discord", "https://169.254.169.254/latest/meta-data"),
    ("slack", DISCORD),                                                       # right service, wrong box
])
def test_only_real_slack_and_discord_urls(alice, kind, url):
    assert save(alice, kind, url).status_code == 400


def test_events_can_be_chosen_but_not_invented(alice):
    assert save(alice, events=["web_research.completed"]).json()["events"] == ["web_research.completed"]
    assert save(alice, events=["anything.else"]).status_code == 400
    assert save(alice, events=["workflow_run.finished"]).status_code == 400     # not available yet


def test_update_without_url_keeps_the_saved_one(alice):
    save(alice)
    res = alice.request("PUT", "/api/py/notifications/channels/slack", json={"events": [], "enabled": False})
    assert res.status_code == 200 and res.json()["enabled"] is False and res.json()["url_hint"].endswith("wxyz")
    # A first save needs a URL
    assert alice.request("PUT", "/api/py/notifications/channels/discord", json={"events": []}).status_code == 400


def test_only_owners_manage_notifications(alice, bob):
    ws = make_team(alice)
    join(alice, ws, bob, "bob@example.com", "editor")
    assert save(alice, workspace=ws).status_code == 200
    assert save(bob, workspace=ws).status_code == 403
    assert bob.post("/api/py/notifications/channels/slack/test", workspace=ws).status_code == 403
    assert bob.delete("/api/py/notifications/channels/slack", workspace=ws).status_code == 403
    seen = bob.get("/api/py/notifications", workspace=ws).json()
    assert seen["can_edit"] is False and seen["channels"][0]["url_hint"] and SLACK not in str(seen)
    # Bob's own personal workspace has nothing
    assert bob.get("/api/py/notifications").json()["channels"] == []


def test_needs_encryption_key(alice, monkeypatch):
    monkeypatch.setattr(config, "SECRETS_ENCRYPTION_KEY", "")
    assert save(alice).status_code == 503
    assert alice.get("/api/py/notifications").json()["configured"] is False


def test_delete(alice):
    save(alice)
    assert alice.delete("/api/py/notifications/channels/slack").status_code == 200
    assert alice.delete("/api/py/notifications/channels/slack").status_code == 404


# ---------------------------------------------------------------------------
# Test message
# ---------------------------------------------------------------------------

def test_send_test_message(alice, sent):
    save(alice, "discord", DISCORD)
    res = alice.post("/api/py/notifications/channels/discord/test")
    assert res.json() == {"ok": True, "error": None}
    url, payload = sent[0]
    assert url == DISCORD and payload["allowed_mentions"] == {"parse": []}
    assert payload["embeds"][0]["title"].startswith("Test message")
    assert alice.get("/api/py/notifications").json()["channels"][0]["last_sent_at"] is not None
    # Cooldown
    assert alice.post("/api/py/notifications/channels/discord/test").status_code == 429


def test_test_message_reports_a_dead_webhook(alice, sent):
    save(alice)
    sent.status = 404
    res = alice.post("/api/py/notifications/channels/slack/test").json()
    assert res["ok"] is False and "rejected" in res["error"]
    assert "rejected" in alice.get("/api/py/notifications").json()["channels"][0]["last_error"]


def test_test_needs_a_saved_channel(alice, sent):
    assert alice.post("/api/py/notifications/channels/slack/test").status_code == 404


# ---------------------------------------------------------------------------
# Events
# ---------------------------------------------------------------------------

def test_event_goes_only_to_subscribed_enabled_channels_in_that_workspace(alice, bob, sent):
    ws = alice.me()["workspace_id"]
    save(alice, "slack", SLACK, events=["web_research.completed"])
    save(alice, "discord", DISCORD, events=["pr_review.completed"])
    save(bob)   # another workspace

    service.web_research_finished(ws, "quantum <!channel> batteries", 7, "Alice", "conv-1")
    assert [u for u, _ in sent] == [SLACK]
    text = sent[0][1]["text"]
    assert "&lt;!channel&gt;" in text and "<!channel>" not in text           # can't ping the channel
    assert "/modules/web-research-agent?sessionId=conv-1" in text and "*Sources:* 7" in text

    sent.clear()
    alice.request("PUT", "/api/py/notifications/channels/slack", json={"enabled": False, "events": ["web_research.completed"]})
    service.web_research_finished(ws, "again", 1, None, None)
    assert sent == []


def test_pr_review_posted_notifies(client, alice, sent, monkeypatch):
    from app.github import reviewer
    from tests import test_github as tg
    monkeypatch.setattr(config, "GITHUB_WEBHOOK_SECRET", tg.SECRET)
    monkeypatch.setattr(reviewer, "submit", lambda rid: None)
    save(alice, "discord", DISCORD)
    review_id = tg.queued_review(client, alice)
    monkeypatch.setattr(reviewer, "InstallationClient", tg.FakeGitHub("c" * 40))
    monkeypatch.setattr(reviewer, "stream_review", lambda *a, **k: iter([tg.fake_review_result()]))

    reviewer.run_review(review_id)

    [(url, payload)] = sent
    embed = payload["embeds"][0]
    assert url == DISCORD and embed["title"] == "Review posted on acme/api#7" and embed["description"] == "Add login"
    assert embed["url"].endswith("#review-1") and embed["color"] == service.TONES["bad"]
    assert ("Health score", "70/100") in [(f["name"], f["value"]) for f in embed["fields"]]
    assert ("Findings", "2 (1 critical, 1 low)") in [(f["name"], f["value"]) for f in embed["fields"]]


def test_notify_never_raises(alice, monkeypatch):
    def boom(*a):
        raise RuntimeError("pool is gone")
    monkeypatch.setattr(service, "_run_in_background", boom)
    service.web_research_finished(alice.me()["workspace_id"], "q", 1, None, None)   # no exception


def test_slack_retries_once_on_429(monkeypatch):
    responses = [httpx.Response(429, headers={"retry-after": "0"}, request=httpx.Request("POST", SLACK)),
                 httpx.Response(200, text="ok", request=httpx.Request("POST", SLACK))]
    monkeypatch.setattr(service, "_post", lambda url, payload: responses.pop(0))
    assert service.send("slack", SLACK, service.Message(title="hi")) is None
