"""Parental controls (workspace policy), usage numbers, and Teams / generic webhook channels."""

import httpx
import pytest
from sqlalchemy import insert

from app.core import policy
from app.core.db import transaction
from app.core.schema import audit_events
from app.notifications import service
from tests.test_notifications import save, sent  # noqa: F401  (fixture)
from tests.test_workspaces import join, make_team

POLICY = "/api/py/workspaces/current/policy"
TEAMS = ("https://prod-27.westus.logic.azure.com:443/workflows/abc123DEF/triggers/manual/paths/invoke"
         "?api-version=2016-06-01&sp=%2Ftriggers%2Fmanual%2Frun&sv=1.0&sig=AbC-123_x")


def put_policy(user, ws, **rules):
    body = {"disabled_modules": [], "blocked_domains": [], "daily_ai_limit": None, **rules}
    return user.request("PUT", POLICY, workspace=ws, json=body)


def log_ai(user, ws, action="chat.message", n=1):
    with transaction() as conn:
        for _ in range(n):
            conn.execute(insert(audit_events).values(workspace_id=ws, user_id=user.id, action=action))


@pytest.fixture
def team(alice, bob):
    ws = make_team(alice)
    join(alice, ws, bob, "bob@example.com", role="editor")
    return ws


# ---------------------------------------------------------------------------
# Policy rules
# ---------------------------------------------------------------------------

def test_defaults_and_only_owners_edit(alice, bob, team):
    got = bob.get(POLICY, workspace=team).json()
    assert got["disabled_modules"] == [] and got["daily_ai_limit"] is None
    assert got["can_edit"] is False and got["applies_to_me"] is True
    assert alice.get(POLICY, workspace=team).json()["applies_to_me"] is False
    assert put_policy(bob, team, daily_ai_limit=5).status_code == 403


def test_validation(alice, team):
    assert put_policy(alice, team, disabled_modules=["nope"]).status_code == 400
    assert put_policy(alice, team, daily_ai_limit=0).status_code == 400
    assert put_policy(alice, team, blocked_domains=["not a site"]).status_code == 400
    too_many = [f"site{i}.com" for i in range(policy.MAX_BLOCKED_DOMAINS + 1)]
    assert put_policy(alice, team, blocked_domains=too_many).status_code == 400

    res = put_policy(alice, team, blocked_domains=["https://www.Example.com/page", "example.com", " ", "games.io"])
    assert res.status_code == 200, res.text
    assert res.json()["blocked_domains"] == ["example.com", "games.io"]


def test_disabled_module_blocks_members_but_not_owners(alice, bob, team):
    assert put_policy(alice, team, disabled_modules=["web-research-agent", "workflow-automation"]).status_code == 200

    res = bob.get("/api/py/web-research/capabilities", workspace=team)
    assert res.status_code == 403 and "turned off" in res.json()["detail"]
    assert bob.get("/api/py/workflows", workspace=team).status_code == 403
    assert bob.get(POLICY, workspace=team).json()["my_blocked_modules"] == ["web-research-agent", "workflow-automation"]

    assert alice.get("/api/py/web-research/capabilities", workspace=team).status_code == 200
    # Bob's own workspace is unaffected
    assert bob.get("/api/py/web-research/capabilities").status_code == 200
    # Public workflow webhooks are not behind sign-in, so the guard leaves them alone
    assert bob.client.post("/api/py/workflow-hooks/not-a-token").status_code not in (401, 403)


def test_daily_ai_limit(alice, bob, team):
    assert put_policy(alice, team, daily_ai_limit=2).status_code == 200
    log_ai(bob, team, n=2)

    res = bob.post("/api/py/web-research/followup", workspace=team, json={})
    assert res.status_code == 429 and "limit of 2" in res.json()["detail"]
    assert bob.post("/api/py/chat", workspace=team, json={}).status_code == 429
    # Reading is never limited
    assert bob.get("/api/py/web-research/capabilities", workspace=team).status_code == 200
    # Owners aren't limited
    log_ai(alice, team, n=5)
    assert alice.post("/api/py/web-research/followup", workspace=team, json={}).status_code == 422
    # Other actions don't count
    assert bob.get(POLICY, workspace=team).json()["my_ai_requests_24h"] == 2


def test_blocked_sites(alice, bob, team):
    assert put_policy(alice, team, blocked_domains=["example.com", "youtube.com"]).status_code == 200
    res = bob.post("/api/py/ingest/url", workspace=team, json={"session_id": "s1", "url": "https://news.example.com/a"})
    assert res.status_code == 403 and "blocked" in res.json()["detail"]
    res = bob.post("/api/py/ingest/youtube", workspace=team,
                   json={"session_id": "s1", "youtube_url": "https://www.youtube.com/watch?v=abc"})
    assert res.status_code == 403

    assert policy.with_blocked(team, ["foo.org", "example.com"]) == ["foo.org", "example.com", "youtube.com"]
    assert policy.host_blocked("www.sub.example.com", ["example.com"])
    assert not policy.host_blocked("notexample.com", ["example.com"])


# ---------------------------------------------------------------------------
# Usage
# ---------------------------------------------------------------------------

def test_usage_counts_and_member_breakdown(alice, bob, team):
    log_ai(bob, team, "chat.message", 3)
    log_ai(alice, team, "code_review.run", 2)
    log_ai(alice, team, "web_research.followup", 1)
    log_ai(alice, team, "workspace.rename", 4)            # not usage

    res = alice.get("/api/py/usage?days=7", workspace=team)
    assert res.status_code == 200, res.text
    u = res.json()
    assert u["totals"]["chat_messages"] == 3 and u["totals"]["code_reviews"] == 2 and u["totals"]["web_research"] == 1
    assert len(u["daily"]) == 7 and sum(d["chat_messages"] for d in u["daily"]) == 3
    assert {m["user_id"]: m["requests"] for m in u["members"]} == {bob.id: 3, alice.id: 3}
    assert u["limits"] and u["tokens"]["prompt_runs"]["runs"] == 0

    member_view = bob.get("/api/py/usage", workspace=team).json()
    assert member_view["members"] is None and member_view["totals"]["chat_messages"] == 3
    assert bob.get("/api/py/usage?days=12", workspace=team).status_code == 422


# ---------------------------------------------------------------------------
# Teams and generic webhooks
# ---------------------------------------------------------------------------

@pytest.fixture
def public_dns(monkeypatch):
    monkeypatch.setattr(service, "_resolve", lambda host, port: ["93.184.216.34"])


def test_teams_channel(alice, sent):
    assert save(alice, "teams", "https://evil.example.com/workflows/x").status_code == 400
    res = save(alice, "teams", TEAMS)
    assert res.status_code == 200, res.text
    assert alice.post("/api/py/notifications/channels/teams/test").json()["ok"] is True
    url, payload = sent[-1]
    card = payload["attachments"][0]["content"]
    assert url == TEAMS and card["type"] == "AdaptiveCard" and card["actions"][0]["type"] == "Action.OpenUrl"


def test_teams_text_cannot_forge_links():
    card = service.teams_payload(service.Message(title="[click](https://evil)"))["attachments"][0]["content"]
    assert "](" not in card["body"][0]["text"]


def test_generic_webhook(alice, sent, public_dns):
    assert save(alice, "webhook", "http://hooks.example.com/x").status_code == 400
    assert "Slack" in save(alice, "webhook", "https://hooks.slack.com/services/T0A/B0B/abc").json()["detail"]
    res = save(alice, "webhook", "https://hooks.example.com/prodsuite?token=abc")
    assert res.status_code == 200, res.text
    assert "token=abc" not in str(alice.get("/api/py/notifications").json())

    assert alice.post("/api/py/notifications/channels/webhook/test").json()["ok"] is True
    payload = sent[-1][1]
    assert payload["event"] == "test" and payload["source"] and isinstance(payload["fields"], dict)
    assert payload["title"].startswith("Test message")


@pytest.mark.parametrize("address", ["127.0.0.1", "10.1.2.3", "169.254.169.254", "192.168.0.5", "::1", "fd00::1"])
def test_generic_webhook_refuses_private_addresses(alice, monkeypatch, address):
    monkeypatch.setattr(service, "_resolve", lambda host, port: ["93.184.216.34", address])
    res = save(alice, "webhook", "https://sneaky.example.com/hook")
    assert res.status_code == 400 and "private" in res.json()["detail"]


def test_generic_webhook_rechecks_dns_when_sending(alice, sent, monkeypatch, public_dns):
    assert save(alice, "webhook", "https://hooks.example.com/x").status_code == 200
    monkeypatch.setattr(service, "_resolve", lambda host, port: ["10.0.0.7"])   # DNS changed after saving
    body = alice.post("/api/py/notifications/channels/webhook/test").json()
    assert body["ok"] is False and "private" in body["error"] and not sent


def test_generic_webhook_errors_dont_echo_the_response(alice, sent, public_dns):
    assert save(alice, "webhook", "https://hooks.example.com/x").status_code == 200
    sent.status = 400
    body = alice.post("/api/py/notifications/channels/webhook/test").json()
    assert body["error"] == "The webhook answered 400."
