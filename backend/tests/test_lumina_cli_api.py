"""
Backend support for the `lumina` CLI: personal access tokens and the CLI review
API (start, resume with local files, project rules, saving to history, status).
"""

import json
import uuid

import pytest
from sqlalchemy import text

from app import config
from app.code_review_agent import context_builder, specialist_agents
from app.core import llm_client

REVIEW_JSON = json.dumps({
    "findings": [
        {"agent": "bug", "description": "Division by zero when b is 0", "severity": "high",
         "line_ref": "calc.py:L2", "category": "logic_error", "confidence": 0.9,
         "fix": {"original_code": "return a / b", "suggested_code": "return a / b if b else 0"}},
        {"agent": "quality", "description": "Name is unclear", "severity": "low",
         "line_ref": "calc.py:L1", "category": "quality", "confidence": 0.8},
    ],
    "explanation": "One real bug.", "refactoring": ["Rename div"], "unit_tests": "def test_div(): ...",
})


@pytest.fixture
def fake_review(monkeypatch):
    """Included models available, and a scripted reviewer."""
    monkeypatch.setattr(config, "PLATFORM_LLM_ENABLED", True)
    monkeypatch.setattr(config, "OPENROUTER_API_KEY", "server-key")
    monkeypatch.setattr(llm_client, "OPENROUTER_API_KEY", "server-key")
    calls = {"review": [], "context": []}

    def review(prompt, cancel, **kw):
        calls["review"].append({"prompt": prompt, **kw})
        return REVIEW_JSON

    def context(prompt, **kw):
        calls["context"].append(prompt)
        return '{"needs_files": ["calc.py"]}' if "+++ b/calc.py" in prompt else '{"needs_files": []}'

    monkeypatch.setattr(specialist_agents, "generate_text_cancellable", review)
    monkeypatch.setattr(context_builder, "generate_text", context)
    return calls


def new_token(user, name="laptop", **kw):
    r = user.post("/api/py/tokens", json={"name": name, **kw})
    assert r.status_code == 201, r.text
    return r.json()


def as_token(client, token, method, url, **kw):
    headers = {"Authorization": f"Bearer {token}", **kw.pop("headers", {})}
    return client.request(method, url, headers=headers, **kw)


FILES = "--- FILE: calc.py ---\ndef div(a, b):\n    return a / b\n"
DIFF = ("diff --git a/calc.py b/calc.py\n--- a/calc.py\n+++ b/calc.py\n@@ -1,2 +1,2 @@\n"
        " def div(a, b):\n-    return a // b\n+    return a / b\n")


# ---------------------------------------------------------------------------
# Tokens
# ---------------------------------------------------------------------------

def test_token_is_shown_once_and_acts_as_its_user(client, alice):
    created = new_token(alice)
    token = created["token"]
    assert token.startswith("lum_") and created["hint"].startswith("lum_") and token not in json.dumps(
        alice.get("/api/py/tokens").json())
    assert created["expires_at"]                                      # 90 days by default

    me = as_token(client, token, "GET", "/api/py/me").json()
    assert me["user_id"] == alice.id and me["is_admin"] is False

    from app.core.db import engine
    with engine.begin() as conn:
        stored = conn.execute(text("SELECT token_hash FROM api_tokens")).scalar_one()
    assert token not in stored and len(stored) == 64                 # only the hash is kept


def test_tokens_only_reach_cli_endpoints(client, alice):
    token = new_token(alice)["token"]
    for method, url in [("GET", "/api/py/tokens"), ("POST", "/api/py/tokens"), ("GET", "/api/py/conversations"),
                        ("GET", "/api/py/workspaces/current/members"), ("POST", "/api/py/code-review/jobs")]:
        r = as_token(client, token, method, url, json={})
        assert r.status_code == 403, (method, url, r.status_code)
    assert as_token(client, token, "GET", "/api/v1/review/status").status_code == 200


def test_revoked_expired_and_foreign_tokens_are_refused(client, alice, bob):
    token = new_token(alice)["token"]
    assert as_token(client, token, "DELETE", "/api/py/tokens/current").status_code == 204
    assert as_token(client, token, "GET", "/api/py/me").status_code == 401

    second = new_token(alice, "ci")
    assert bob.delete(f"/api/py/tokens/{second['id']}").status_code == 404       # not Bob's to revoke
    assert alice.delete(f"/api/py/tokens/{second['id']}").status_code == 204
    assert as_token(client, second["token"], "GET", "/api/py/me").status_code == 401

    third = new_token(alice, "old")
    from app.core.db import engine
    with engine.begin() as conn:
        conn.execute(text("UPDATE api_tokens SET expires_at = now() - interval '1 day' WHERE id = :id"),
                     {"id": third["id"]})
    assert as_token(client, third["token"], "GET", "/api/py/me").status_code == 401
    assert [t["expired"] for t in alice.get("/api/py/tokens").json()] == [True]

    assert as_token(client, "lum_" + "x" * 43, "GET", "/api/py/me").status_code == 401


def test_token_is_bound_to_its_workspace(client, alice):
    token = new_token(alice)["token"]
    r = as_token(client, token, "GET", "/api/py/me", headers={"X-Workspace-Id": str(uuid.uuid4())})
    assert r.status_code == 403


def test_never_expiring_token(client, alice):
    created = new_token(alice, expires_in_days=None)
    assert created["expires_at"] is None


# ---------------------------------------------------------------------------
# Reviews through the CLI API
# ---------------------------------------------------------------------------

def test_file_review_is_saved_to_history(client, alice, fake_review):
    token = new_token(alice)["token"]
    r = as_token(client, token, "POST", "/api/v1/review/cli",
                 json={"repo_name": "calc", "git_diff": FILES, "source": "files",
                       "rules": ["  Never divide   without checking for zero  ", ""]})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "complete" and body["health_score"] == 88          # 100 - 10 (high) - 2 (low)
    assert body["fixes"][0]["file_path"] == "calc.py"
    assert "Never divide without checking for zero" in fake_review["review"][0]["system"]
    assert not fake_review["context"]                                           # files mode: no tool calls

    history = as_token(client, token, "GET", "/api/v1/review/history").json()
    assert history[0]["id"] == body["conversation_id"] and history[0]["title"] == "CLI · calc"
    item = as_token(client, token, "GET", f"/api/v1/review/history/{body['conversation_id']}").json()
    assert item["result"]["health_score"] == 88 and item["input_preview"].startswith("--- FILE: calc.py")
    # Shows up in the web app's Code Reviewer history too
    assert alice.get("/api/py/conversations", params={"module": "code-reviewer"}).json()[0]["id"] == body["conversation_id"]


def test_diff_review_pauses_for_files_and_resumes(client, alice, bob, fake_review):
    token = new_token(alice)["token"]
    r = as_token(client, token, "POST", "/api/v1/review/cli",
                 json={"repo_name": "calc", "git_diff": DIFF, "save": False})
    body = r.json()
    assert body["status"] == "pending_tools"
    call = body["tool_calls"][0]
    assert call["tool_name"] == "read_file" and call["arguments"] == {"filepath": "calc.py"}

    # Another user can't resume Alice's review
    stolen = bob.post("/api/v1/review/tool_result", json={"session_id": body["session_id"],
                                                          "results": [{"tool_call_id": call["id"], "result": "x"}]})
    assert stolen.status_code == 404

    done = as_token(client, token, "POST", "/api/v1/review/tool_result",
                    json={"session_id": body["session_id"],
                          "results": [{"tool_call_id": call["id"], "result": "def div(a, b):\n    return a / b\n"}]})
    assert done.status_code == 200, done.text
    out = done.json()
    assert out["status"] == "complete" and out["conversation_id"] is None   # save=False
    assert "def div(a, b)" in fake_review["review"][0]["prompt"]           # the file reached the reviewer


def test_review_input_limits(client, alice, fake_review):
    token = new_token(alice)["token"]
    big = "--- FILE: a.py ---\n" + "x = 1\n" * 30000
    assert as_token(client, token, "POST", "/api/v1/review/cli", json={"git_diff": big}).status_code == 413
    assert as_token(client, token, "POST", "/api/v1/review/cli", json={"git_diff": "  "}).status_code == 400


def test_status_reports_model_and_role(client, alice, fake_review):
    token = new_token(alice)["token"]
    s = as_token(client, token, "GET", "/api/v1/review/status").json()
    assert s["can_review"] is True and s["via_token"] is True and s["model"] and s["model_error"] is None


def test_history_item_from_another_module_is_hidden(client, alice):
    token = new_token(alice)["token"]
    sid = str(uuid.uuid4())
    from app.core.auth import AuthContext
    me = alice.me()
    from app.core.database import save_exchange
    save_exchange(AuthContext(user_id=alice.id, workspace_id=me["workspace_id"], role="owner", is_admin=False),
                  sid, "chat", "research-assistant", "q", "a")
    assert as_token(client, token, "GET", f"/api/v1/review/history/{sid}").status_code == 404
