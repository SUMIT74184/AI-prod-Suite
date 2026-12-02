"""Creating the GitHub App from inside the app (manifest flow): admins only, secrets encrypted."""

import json

import pytest
from sqlalchemy import select, update

from app import config
from app.core import crypto
from app.core.db import transaction
from app.core.schema import github_app_config, users
from app.github import app_setup
from app.routers import github as github_router

HOOK = "https://smee.io/abc123XYZ"
CONVERTED = {
    "id": 424242, "slug": "prodsuite-reviewer-test", "client_id": "Iv23.test", "client_secret": "cs-secret",
    "webhook_secret": "wh-secret", "pem": "-----BEGIN RSA PRIVATE KEY-----\nMIIfake\n-----END RSA PRIVATE KEY-----\n",
    "owner": {"login": "alice-gh"}, "html_url": "https://github.com/apps/prodsuite-reviewer-test",
}


@pytest.fixture(autouse=True)
def no_github_env(monkeypatch):
    """Start every test with no GitHub App configured, and restore config afterwards."""
    for f in app_setup._FIELDS:
        monkeypatch.setattr(config, f, "")
    monkeypatch.setattr(config, "GITHUB_APP_PRIVATE_KEY_PATH", "")
    monkeypatch.setattr(app_setup, "_ENV_APP_ID", "")
    monkeypatch.setattr(app_setup, "_loaded", {"source": None, "row": None, "checked": 0.0})
    github_router._setups.clear()


def make_admin(user):
    user.me()
    with transaction() as conn:
        conn.execute(update(users).where(users.c.id == user.id).values(is_admin=True))


def start(user, **kw):
    body = {"name": "ProdSuite Reviewer", "webhook_url": HOOK, **kw}
    return user.post("/api/py/github/setup/manifest", json=body)


def test_status_says_who_can_set_up(alice, bob):
    make_admin(alice)
    s = alice.get("/api/py/github/status").json()
    assert s["configured"] is False and s["can_setup"] is True and s["app_source"] is None
    assert bob.get("/api/py/github/status").json()["can_setup"] is False


def test_only_admins(alice):
    assert start(alice).status_code == 403
    assert alice.post("/api/py/github/setup/complete", json={"code": "x", "state": "y"}).status_code == 403
    assert alice.post("/api/py/github/setup/smee").status_code == 403
    assert alice.delete("/api/py/github/setup").status_code == 403


def test_manifest(alice):
    make_admin(alice)
    res = start(alice, public=True, organization="acme-inc")
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["post_url"] == f"https://github.com/organizations/acme-inc/settings/apps/new?state={body['state']}"
    m = json.loads(body["manifest"])
    assert m["hook_attributes"] == {"url": HOOK, "active": True} and m["public"] is True
    assert m["default_permissions"] == {"pull_requests": "write", "contents": "read", "metadata": "read"}
    assert m["default_events"] == ["pull_request"] and m["request_oauth_on_install"] is True
    assert m["redirect_url"].endswith("/modules/code-reviewer/github/setup")
    assert m["callback_urls"][0].endswith("/modules/code-reviewer/github")


@pytest.mark.parametrize("kw", [
    {"webhook_url": "http://localhost:8000/api/py/github/webhook"},
    {"webhook_url": "https://127.0.0.1/hook"},
    {"webhook_url": "ftp://example.com"},
    {"name": "x" * 35},
    {"name": "  "},
    {"organization": "bad org!"},
])
def test_manifest_rejects_bad_input(alice, kw):
    make_admin(alice)
    assert start(alice, **kw).status_code == 400


def test_complete_saves_encrypted_and_enables_connect(alice, monkeypatch):
    make_admin(alice)
    monkeypatch.setattr(app_setup, "convert", lambda code: CONVERTED if code == "good-code" else pytest.fail(code))
    state = start(alice).json()["state"]

    res = alice.post("/api/py/github/setup/complete", json={"code": "good-code", "state": state})
    assert res.status_code == 200, res.text
    assert res.json()["slug"] == "prodsuite-reviewer-test" and res.json()["webhook_url"] == HOOK

    # Secrets never stored or returned in the clear
    with transaction() as conn:
        stored = conn.execute(select(github_app_config.c.secrets_encrypted)).scalar_one()
    assert "wh-secret" not in stored and "MIIfake" not in stored
    assert json.loads(crypto.decrypt(stored))["webhook_secret"] == "wh-secret"
    status = alice.get("/api/py/github/status").json()
    assert "wh-secret" not in json.dumps(status) and "cs-secret" not in json.dumps(status)

    # Live without a restart
    assert status["configured"] is True and status["app_source"] == "app" and status["app_slug"] == "prodsuite-reviewer-test"
    assert config.GITHUB_WEBHOOK_SECRET == "wh-secret" and config.GITHUB_APP_ID == "424242"
    urls = alice.post("/api/py/github/connect").json()
    assert urls["install_url"].startswith("https://github.com/apps/prodsuite-reviewer-test/installations/new")
    assert "client_id=Iv23.test" in urls["authorize_url"]

    # The state is single-use
    assert alice.post("/api/py/github/setup/complete", json={"code": "good-code", "state": state}).status_code == 400


def test_state_must_belong_to_the_admin(alice, bob, monkeypatch):
    make_admin(alice)
    make_admin(bob)
    monkeypatch.setattr(app_setup, "convert", lambda code: CONVERTED)
    state = start(alice).json()["state"]
    assert bob.post("/api/py/github/setup/complete", json={"code": "c", "state": state}).status_code == 400
    assert bob.post("/api/py/github/setup/complete", json={"code": "c", "state": "made-up"}).status_code == 400


def test_stored_app_is_loaded_at_startup_and_can_be_forgotten(alice, monkeypatch):
    make_admin(alice)
    monkeypatch.setattr(app_setup, "convert", lambda code: CONVERTED)
    alice.post("/api/py/github/setup/complete", json={"code": "c", "state": start(alice).json()["state"]})

    # Simulate a fresh process
    for f in app_setup._FIELDS:
        setattr(config, f, "")
    app_setup._loaded.update(source=None, row=None, checked=0.0)
    app_setup.load(force=True)
    assert config.GITHUB_APP_SLUG == "prodsuite-reviewer-test" and config.GITHUB_APP_PRIVATE_KEY.startswith("-----BEGIN")

    assert alice.delete("/api/py/github/setup").status_code == 200
    assert config.GITHUB_APP_ID == "" and alice.get("/api/py/github/status").json()["configured"] is False


def test_env_configuration_wins(alice, monkeypatch):
    make_admin(alice)
    monkeypatch.setattr(app_setup, "_ENV_APP_ID", "999")
    monkeypatch.setattr(app_setup, "_loaded", {"source": "env", "row": None, "checked": 0.0})
    assert start(alice).status_code == 409
    assert alice.get("/api/py/github/status").json()["can_setup"] is False


def test_needs_encryption_key(alice, monkeypatch):
    make_admin(alice)
    monkeypatch.setattr(config, "SECRETS_ENCRYPTION_KEY", "")
    assert start(alice).status_code == 503


def test_smee_channel(alice, monkeypatch):
    make_admin(alice)
    monkeypatch.setattr(app_setup, "new_smee_channel", lambda: "https://smee.io/newChannel1")
    assert alice.post("/api/py/github/setup/smee").json() == {"url": "https://smee.io/newChannel1"}
