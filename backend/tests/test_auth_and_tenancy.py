"""Sign-in, workspace isolation, roles and admin access."""

import json

import pytest
from sqlalchemy import insert, select, update

from app.core.db import transaction
from app.core.schema import audit_events, memberships, users, workspaces
from tests.conftest import _KEY, make_token, new_user_id

# The GitHub webhook has no user; it is verified by its HMAC signature instead (tests/test_github.py)
# The workflow webhook is public by design: its long random token is the credential (test_workflow_triggers.py)
PUBLIC_PATHS = {"/api/py/health", "/api/py/github/webhook", "/api/py/workflow-hooks/{token}",
                "/docs", "/docs/oauth2-redirect", "/openapi.json", "/redoc"}


# ---------------------------------------------------------------------------
# Every route is protected
# ---------------------------------------------------------------------------

def _depends_on(dependant, target) -> bool:
    return any(d.call is target or _depends_on(d, target) for d in dependant.dependencies)


def test_every_route_requires_sign_in(app):
    from fastapi.routing import APIRoute
    from app.core.auth import current_ctx
    unprotected = [r.path for r in app.routes
                   if isinstance(r, APIRoute) and r.path not in PUBLIC_PATHS
                   and not _depends_on(r.dependant, current_ctx)]
    assert unprotected == [], f"routes without a sign-in check: {unprotected}"


@pytest.mark.parametrize("method,path", [
    ("GET", "/api/py/me"),
    ("GET", "/api/py/conversations"),
    ("POST", "/api/py/code-review/jobs"),
    ("GET", "/api/py/prompt-playground/prompts"),
    ("GET", "/api/py/admin/overview"),
])
def test_no_token_is_401(client, method, path):
    assert client.request(method, path, json={}).status_code == 401


def test_health_is_public(client):
    assert client.get("/api/py/health").status_code == 200


# ---------------------------------------------------------------------------
# Token verification
# ---------------------------------------------------------------------------

def test_token_signed_by_another_key_is_rejected(client):
    from cryptography.hazmat.primitives.asymmetric import rsa
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    token = make_token(new_user_id(), key=other)
    assert client.get("/api/py/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_expired_token_is_rejected(client):
    token = make_token(new_user_id(), expires_in=-120)
    assert client.get("/api/py/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_wrong_issuer_is_rejected(client):
    token = make_token(new_user_id(), issuer="https://evil.example.com")
    assert client.get("/api/py/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_token_for_another_site_is_rejected(client):
    token = make_token(new_user_id(), azp="https://evil.example.com")
    assert client.get("/api/py/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_unsigned_token_is_rejected(client):
    import jwt as pyjwt
    token = pyjwt.encode({"sub": new_user_id(), "iss": "https://test.clerk.accounts.dev"}, key=None, algorithm="none")
    assert client.get("/api/py/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_session_cookie_works_for_same_origin_requests(client):
    """EventSource can't send headers, so Clerk's __session cookie is accepted too."""
    uid = new_user_id()
    client.cookies.set("__session", make_token(uid))
    res = client.get("/api/py/me")
    client.cookies.clear()
    assert res.status_code == 200 and res.json()["user_id"] == uid


# ---------------------------------------------------------------------------
# First sign-in
# ---------------------------------------------------------------------------

def test_first_request_creates_user_and_personal_workspace(alice):
    me = alice.me()
    assert me["user_id"] == alice.id and me["role"] == "owner" and me["is_admin"] is False
    with transaction() as conn:
        ws = conn.execute(select(workspaces).where(workspaces.c.id == me["workspace_id"])).mappings().one()
        roles = conn.execute(select(memberships.c.role).where(memberships.c.user_id == alice.id)).scalars().all()
        actions = conn.execute(select(audit_events.c.action).where(audit_events.c.user_id == alice.id)).scalars().all()
    assert ws["kind"] == "personal" and roles == ["owner"] and "user.created" in actions
    # A second request reuses the same workspace
    assert alice.me()["workspace_id"] == me["workspace_id"]


def test_user_id_in_body_is_ignored(alice, bob):
    """The old API took user_id from the client; now only the token counts."""
    bob_ws = bob.me()["workspace_id"]
    alice.post("/api/py/prompt-playground/prompts",
               json={"name": "mine", "user_prompt": "hi", "user_id": bob.id})
    names = [p["name"] for p in bob.get("/api/py/prompt-playground/prompts").json()]
    assert "mine" not in names and bob_ws != alice.me()["workspace_id"]


# ---------------------------------------------------------------------------
# Workspace isolation
# ---------------------------------------------------------------------------

def _save_conversation(user, conv_id, module="code-reviewer"):
    from app.core.auth import AuthContext
    from app.core.database import save_exchange
    me = user.me()
    ctx = AuthContext(user_id=user.id, workspace_id=me["workspace_id"], role="owner", is_admin=False)
    save_exchange(ctx, conv_id, "Snippet Review", module, "print(1)", json.dumps({"findings": []}))


def test_conversations_are_private_to_the_workspace(alice, bob):
    _save_conversation(alice, "conv-alice-1")

    assert [c["id"] for c in alice.get("/api/py/conversations").json()] == ["conv-alice-1"]
    history = alice.get("/api/py/conversations/conv-alice-1").json()
    assert [m["role"] for m in history["messages"]] == ["user", "assistant"]

    assert bob.get("/api/py/conversations").json() == []
    assert bob.get("/api/py/conversations/conv-alice-1").status_code == 404
    assert bob.patch("/api/py/conversations/conv-alice-1", json={"title": "x"}).status_code == 404
    assert bob.delete("/api/py/conversations/conv-alice-1").status_code == 404
    # Bob can't attach a review, document or chat to Alice's conversation id either
    assert bob.post("/api/py/code-review/jobs", json={"code": "x=1", "session_id": "conv-alice-1"}).status_code == 404
    assert bob.get("/api/py/ingest/status/conv-alice-1").status_code == 404
    assert bob.delete("/api/py/ingest/conv-alice-1").status_code == 404
    assert bob.post("/api/py/generate/summary", json={"session_id": "conv-alice-1"}).status_code == 404
    # ...and still sees nothing of Alice's
    assert alice.get("/api/py/conversations/conv-alice-1").json()["session"]["title"] == "Snippet Review"


def test_generate_does_not_read_another_workspace(alice, bob, monkeypatch):
    _save_conversation(alice, "conv-alice-2", module="research-assistant")
    from app.routers import generate
    seen = {}
    monkeypatch.setattr(generate, "retrieve", lambda *a, **k: seen.setdefault("called", True) and [])
    from app.core.auth import AuthContext
    bob_ctx = AuthContext(user_id=bob.id, workspace_id=bob.me()["workspace_id"], role="owner", is_admin=False)
    with pytest.raises(Exception):
        generate.get_context_chunks(bob_ctx, "conv-alice-2", "q", 5)
    assert "called" not in seen


def test_prompts_are_private_to_the_workspace(alice, bob):
    created = alice.post("/api/py/prompt-playground/prompts",
                         json={"name": "Alice prompt", "user_prompt": "Hello {{name}}"}).json()
    pid = created["id"]
    assert created["latest_version"] == 1 and created["versions"][0]["user_prompt"] == "Hello {{name}}"

    assert bob.get(f"/api/py/prompt-playground/prompts/{pid}").status_code == 404
    assert bob.patch(f"/api/py/prompt-playground/prompts/{pid}", json={"name": "x"}).status_code == 404
    assert bob.post(f"/api/py/prompt-playground/prompts/{pid}/versions", json={"user_prompt": "x"}).status_code == 404
    assert bob.delete(f"/api/py/prompt-playground/prompts/{pid}").status_code == 404
    assert pid not in [p["id"] for p in bob.get("/api/py/prompt-playground/prompts").json()]

    v2 = alice.post(f"/api/py/prompt-playground/prompts/{pid}/versions", json={"user_prompt": "v2"}).json()
    assert v2["latest_version"] == 2 and v2["user_prompt"] == "v2"
    assert alice.delete(f"/api/py/prompt-playground/prompts/{pid}").status_code == 200


def test_new_workspace_gets_seed_prompts(alice):
    names = {p["name"] for p in alice.get("/api/py/prompt-playground/prompts").json()}
    assert {"Customer Support Email", "Meeting Summarizer"} <= names


def test_bad_ids_are_404_not_500(alice):
    assert alice.get("/api/py/prompt-playground/prompts/not-a-uuid").status_code == 404
    assert alice.get("/api/py/prompt-playground/history?prompt_id=not-a-uuid").json() == []
    assert alice.get("/api/py/me", workspace="not-a-uuid").status_code == 400


# ---------------------------------------------------------------------------
# Roles in a shared workspace
# ---------------------------------------------------------------------------

def _add_member(workspace_id, user, role):
    user.me()  # make sure the user exists
    with transaction() as conn:
        conn.execute(insert(memberships).values(workspace_id=workspace_id, user_id=user.id, role=role))


def test_workspace_header_needs_membership(alice, bob):
    alice_ws = alice.me()["workspace_id"]
    assert bob.get("/api/py/me", workspace=alice_ws).status_code == 404


def test_viewer_can_read_but_not_write(alice, bob):
    alice_ws = alice.me()["workspace_id"]
    pid = alice.post("/api/py/prompt-playground/prompts", json={"name": "Shared", "user_prompt": "x"}).json()["id"]
    _save_conversation(alice, "conv-shared")
    _add_member(alice_ws, bob, "viewer")

    assert bob.get("/api/py/me", workspace=alice_ws).json()["role"] == "viewer"
    assert bob.get(f"/api/py/prompt-playground/prompts/{pid}", workspace=alice_ws).status_code == 200
    assert bob.get("/api/py/conversations/conv-shared", workspace=alice_ws).status_code == 200

    assert bob.post("/api/py/prompt-playground/prompts", workspace=alice_ws,
                    json={"name": "no", "user_prompt": "x"}).status_code == 403
    assert bob.delete(f"/api/py/prompt-playground/prompts/{pid}", workspace=alice_ws).status_code == 403
    assert bob.post("/api/py/code-review/jobs", workspace=alice_ws, json={"code": "x=1"}).status_code == 403
    assert bob.delete("/api/py/conversations/conv-shared", workspace=alice_ws).status_code == 403


def test_editor_can_write_in_shared_workspace(alice, bob):
    alice_ws = alice.me()["workspace_id"]
    _add_member(alice_ws, bob, "editor")
    res = bob.post("/api/py/prompt-playground/prompts", workspace=alice_ws, json={"name": "By Bob", "user_prompt": "x"})
    assert res.status_code == 200
    assert "By Bob" in [p["name"] for p in alice.get("/api/py/prompt-playground/prompts").json()]


# ---------------------------------------------------------------------------
# Code review jobs and CLI sessions belong to whoever started them
# ---------------------------------------------------------------------------

def test_review_job_cannot_be_streamed_by_another_user(alice, bob):
    job_id = alice.post("/api/py/code-review/jobs", json={"code": "x = 1"}).json()["job_id"]
    res = bob.get(f"/api/py/code-review/jobs/{job_id}/stream")
    assert "not found or expired" in res.text


def test_cli_session_cannot_be_resumed_by_another_user():
    from app.code_review_agent import runner
    with runner._sessions_lock:
        runner._sessions["sess-1"] = (__import__("time").time(), "user_alice")
    try:
        with pytest.raises(ValueError, match="not found"):
            runner.handle_tool_response("sess-1", {}, owner="user_bob")
    finally:
        runner._sessions.pop("sess-1", None)


# ---------------------------------------------------------------------------
# Admin
# ---------------------------------------------------------------------------

def test_admin_routes_need_admin(alice):
    for path in ("/api/py/admin/overview", "/api/py/admin/users", "/api/py/admin/activity"):
        assert alice.get(path).status_code == 403


def test_admin_sees_real_data(alice, bob):
    alice.me(); bob.me()
    with transaction() as conn:
        conn.execute(update(users).where(users.c.id == alice.id).values(is_admin=True))
    overview = alice.get("/api/py/admin/overview").json()
    assert overview["users"]["total"] == 2 and overview["workspaces"] == 2
    listed = alice.get("/api/py/admin/users").json()
    assert listed["total"] == 2 and {u["id"] for u in listed["items"]} == {alice.id, bob.id}
    actions = [a["action"] for a in alice.get("/api/py/admin/activity").json()]
    assert actions.count("user.created") == 2


def test_admin_by_verified_email_only(alice, monkeypatch):
    from app.core import auth
    monkeypatch.setattr(auth, "ADMIN_EMAILS", {"boss@example.com"})
    alice.me()
    with transaction() as conn:
        conn.execute(update(users).where(users.c.id == alice.id).values(email="boss@example.com", email_verified=False))
    assert alice.me()["is_admin"] is False
    with transaction() as conn:
        conn.execute(update(users).where(users.c.id == alice.id).values(email_verified=True))
    assert alice.me()["is_admin"] is True
