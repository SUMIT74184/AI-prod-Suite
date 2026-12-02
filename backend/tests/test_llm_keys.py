"""
Bring your own key: workspace API keys, model choices, routing and fallback.

Providers are faked: OpenAI-compatible calls go to an httpx MockTransport and
Anthropic calls to an httpx2 MockTransport given to the Anthropic SDK. The
included models (the server key) are replaced by a function that answers
"from platform", so no test reaches a real provider.
"""

import json
import threading

import httpx
import httpx2
import pytest
from sqlalchemy import select

from app import config
from app.core import llm_client, llm_connectors, llm_routing
from app.core.db import transaction
from app.core.schema import llm_keys
from app.routers import chat as chat_router
from tests.test_workflows import create, defn, run_to_end, steps_by_id, trigger
from tests.test_workspaces import join, make_team

KEY = "sk-test-abcd1234"
CLAUDE_KEY = "sk-ant-test-5678"


class FakeProviders:
    def __init__(self):
        self.calls = []            # OpenAI-compatible requests
        self.claude_calls = []     # Anthropic requests
        self.status = {}           # host (or "anthropic") -> HTTP status to fail with
        self.text = None           # reply text; default "hello from <host>"

    def _sse(self, parts, usage=None):
        lines = []
        for i, part in enumerate(parts):
            event = {"choices": [{"delta": {"content": part}}]}
            if usage and i == len(parts) - 1:
                event["usage"] = usage
            lines.append(f"data: {json.dumps(event)}\n\n")
        return ("".join(lines) + "data: [DONE]\n\n").encode()

    def openai(self, request: httpx.Request) -> httpx.Response:
        host = request.headers.get("host")
        body = json.loads(request.content) if request.content else None
        self.calls.append({"host": host, "url_host": request.url.host, "path": request.url.path,
                           "auth": request.headers.get("authorization"), "body": body})
        if host in self.status:
            return httpx.Response(self.status[host], json={"error": {"message": "nope"}})
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "gpt-test"}, {"id": "text-embedding-3"}]})
        text = self.text if self.text is not None else f"hello from {host}"
        half = len(text) // 2
        return httpx.Response(200, headers={"content-type": "text/event-stream"},
                              content=self._sse([text[:half], text[half:]], {"prompt_tokens": 3, "completion_tokens": 4}))

    def anthropic(self, request: httpx2.Request) -> httpx2.Response:
        path = request.url.path
        self.claude_calls.append({"path": path, "auth": request.headers.get("authorization"),
                                  "x_api_key": request.headers.get("x-api-key"),
                                  "body": json.loads(request.content) if request.content else None})
        if "anthropic" in self.status:
            return httpx2.Response(self.status["anthropic"], json={"type": "error", "error": {"type": "x", "message": "nope"}})
        model = {"type": "model", "created_at": "2026-01-01T00:00:00Z", "max_tokens": 128000}
        if path == "/v1/models":
            return httpx2.Response(200, json={"data": [{"id": "claude-opus-5-5", "display_name": "Claude Opus 5.5", **model}],
                                              "has_more": False, "first_id": None, "last_id": None})
        if path.startswith("/v1/models/"):
            return httpx2.Response(200, json={"id": path.rsplit("/", 1)[1], "display_name": "x", **model})
        events = [
            ("message_start", {"type": "message_start", "message": {
                "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5-5", "content": [],
                "stop_reason": None, "stop_sequence": None, "usage": {"input_tokens": 7, "output_tokens": 1}}}),
            ("content_block_start", {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}}),
            ("content_block_delta", {"type": "content_block_delta", "index": 0,
                                     "delta": {"type": "text_delta", "text": "hello from Claude"}}),
            ("content_block_stop", {"type": "content_block_stop", "index": 0}),
            ("message_delta", {"type": "message_delta", "delta": {"stop_reason": "end_turn", "stop_sequence": None},
                               "usage": {"output_tokens": 5}}),
            ("message_stop", {"type": "message_stop"}),
        ]
        body = "".join(f"event: {name}\ndata: {json.dumps(data)}\n\n" for name, data in events)
        return httpx2.Response(200, headers={"content-type": "text/event-stream"}, content=body.encode())


@pytest.fixture
def fake(monkeypatch):
    f = FakeProviders()
    monkeypatch.setattr(llm_connectors, "_transport", httpx.MockTransport(f.openai))
    monkeypatch.setattr(llm_connectors, "_anthropic_http_client", httpx2.Client(transport=httpx2.MockTransport(f.anthropic)))
    monkeypatch.setattr(llm_connectors, "_resolve", lambda host, port: ["93.184.216.34"])
    llm_connectors._claude_caps.clear()

    # Included models: a pretend server key whose calls never leave the process
    monkeypatch.setattr(config, "PLATFORM_LLM_ENABLED", True)
    monkeypatch.setattr(config, "OPENROUTER_API_KEY", "server-key")
    monkeypatch.setattr(config, "GEMINI_API_KEY", "")
    monkeypatch.setattr(llm_client, "OPENROUTER_API_KEY", "server-key")

    def platform(prompt, model, cancel=None, timeout=90.0, system="", usage=None, on_chunk=None):
        f.calls.append({"host": "platform"})
        if usage is not None:
            usage.update(provider="openrouter", model=model)
        return "from platform"
    monkeypatch.setattr(llm_client, "_generate_via_openrouter_cancellable", platform)
    monkeypatch.setattr(llm_client, "_generate_via_openrouter", lambda prompt, model, timeout=90.0: "from platform")
    monkeypatch.setattr(llm_client, "_generate_via_openrouter_stream", lambda prompt, model: iter(["from platform"]))
    return f


def add(user, provider, key=KEY, workspace=None, **extra):
    return user.post("/api/py/ai/keys", workspace=workspace, json={"provider": provider, "api_key": key, **extra})


def choose(user, default=None, modules=None, fallback=True, workspace=None):
    res = user.request("PUT", "/api/py/ai/settings", workspace=workspace, json={
        "default": default, "module_choices": modules or {}, "fallback_to_platform": fallback})
    assert res.status_code == 200, res.text
    return res.json()


def test_keys_are_encrypted_owner_only_and_never_shown(alice, bob, fake):
    ws = make_team(alice)
    join(alice, ws, bob, "bob@example.com", role="editor")
    res = add(alice, "openai", workspace=ws)
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["key"]["hint"] == "…1234" and body["key"]["label"] == "OpenAI"
    assert [m["id"] for m in body["models"]] == ["gpt-test"]          # embedding models left out
    assert "abcd1234" not in res.text
    with transaction() as conn:
        stored = conn.execute(select(llm_keys.c.key_encrypted)).scalar_one()
    assert "abcd1234" not in stored

    second = add(alice, "openai", key="sk-other-99998888", workspace=ws)
    assert second.json()["key"]["label"] == "OpenAI 2"                # numbered, not a clash

    view = bob.get("/api/py/ai", workspace=ws)
    assert view.status_code == 200 and view.json()["can_edit"] is False and len(view.json()["keys"]) == 2
    assert "abcd1234" not in view.text and "99998888" not in view.text
    assert add(bob, "openai", workspace=ws).status_code == 403
    assert bob.delete(f"/api/py/ai/keys/{body['key']['id']}", workspace=ws).status_code == 403
    assert bob.request("PUT", "/api/py/ai/settings", workspace=ws, json={}).status_code == 403
    assert alice.get("/api/py/ai").json()["keys"] == []                # her personal workspace has none


def test_a_rejected_key_is_not_saved(alice, fake):
    fake.status["api.mistral.ai"] = 401
    res = add(alice, "mistral")
    assert res.status_code == 400 and "rejected" in res.json()["detail"]
    assert alice.get("/api/py/ai").json()["keys"] == []
    assert add(alice, "nope").status_code == 400
    assert add(alice, "openai", key="short").status_code == 400


def test_each_module_uses_its_chosen_model_and_key(alice, fake):
    oa = add(alice, "openai").json()["key"]["id"]
    an = add(alice, "anthropic", key=CLAUDE_KEY).json()["key"]["id"]
    out = choose(alice, default={"key_id": oa, "model": "gpt-test"},
                 modules={"code-reviewer": {"key_id": an, "model": "claude-opus-5-5"},
                          "web-research-agent": {"key_id": None}}, fallback=False)
    assert out["current"]["code-reviewer"]["description"].startswith("Anthropic")
    assert out["current"]["research-assistant"]["own_key"] and not out["current"]["web-research-agent"]["own_key"]
    ws = alice.me()["workspace_id"]

    usage = {}
    with llm_routing.scope(ws, "research-assistant"):
        text = llm_client.generate_text_cancellable("hi", threading.Event(), system="be brief", usage=usage)
    assert text == "hello from api.openai.com"
    call = fake.calls[-1]
    assert call["auth"] == f"Bearer {KEY}" and call["body"]["model"] == "gpt-test"
    assert call["body"]["messages"][0] == {"role": "system", "content": "be brief"}
    assert usage["billed_to"] == "workspace" and usage["output_tokens"] == 4

    with llm_routing.scope(ws, "code-reviewer"):
        assert llm_client.generate_text("hi") == "hello from Claude"
    sent = [c for c in fake.claude_calls if c["path"] == "/v1/messages"][-1]
    assert CLAUDE_KEY in (sent["auth"] or "") + (sent["x_api_key"] or "")
    assert sent["body"]["model"] == "claude-opus-5-5" and sent["body"]["max_tokens"] == 64000

    with llm_routing.scope(ws, "web-research-agent"):
        assert llm_client.generate_text("hi") == "from platform"


def test_a_failing_key_falls_back_only_when_allowed(alice, fake):
    oa = add(alice, "openai").json()["key"]["id"]
    ws = alice.me()["workspace_id"]
    choose(alice, default={"key_id": oa, "model": "gpt-test"}, fallback=True)
    fake.status["api.openai.com"] = 429

    usage = {}
    with llm_routing.scope(ws, "workflow-automation"):
        assert llm_client.generate_text_cancellable("hi", threading.Event(), usage=usage) == "from platform"
    assert usage["billed_to"] == "platform" and "429" in usage["fallback_reason"]

    choose(alice, default={"key_id": oa, "model": "gpt-test"}, fallback=False)
    with llm_routing.scope(ws, "workflow-automation"), pytest.raises(httpx.HTTPStatusError, match="OpenAI answered HTTP 429"):
        llm_client.generate_text("hi")

    # A bad request is the setup's fault: falling back would hide it
    choose(alice, default={"key_id": oa, "model": "gpt-test"}, fallback=True)
    fake.status["api.openai.com"] = 400
    with llm_routing.scope(ws, "workflow-automation"), pytest.raises(httpx.HTTPStatusError, match="HTTP 400"):
        llm_client.generate_text("hi")


def test_without_included_models_a_key_is_required(alice, fake, monkeypatch):
    monkeypatch.setattr(config, "PLATFORM_LLM_ENABLED", False)
    res = alice.post("/api/py/code-review/jobs", json={"code": "print(1)"})
    assert res.status_code == 409 and "Settings → AI models" in res.json()["detail"]
    assert alice.request("PUT", "/api/py/ai/settings", json={"default": None}).status_code == 400
    oa = add(alice, "openai").json()["key"]["id"]
    assert alice.get("/api/py/ai").json()["current"]["code-reviewer"]["ok"] is False
    assert alice.request("PUT", "/api/py/ai/settings", json={"default": {"key_id": oa, "model": ""}}).status_code == 400
    out = choose(alice, default={"key_id": oa, "model": "gpt-test"})
    assert out["current"]["code-reviewer"]["ok"] and out["current"]["code-reviewer"]["fallback"] is False
    assert alice.post("/api/py/code-review/jobs", json={"code": "print(1)"}).status_code == 200


def test_deleting_a_key_sends_its_modules_back_to_the_default(alice, fake):
    oa = add(alice, "openai").json()["key"]["id"]
    ds = add(alice, "deepseek", key="sk-deep-11112222").json()["key"]["id"]
    choose(alice, default={"key_id": oa, "model": "gpt-test"},
           modules={"code-reviewer": {"key_id": ds, "model": "deepseek-chat"}})
    out = alice.delete(f"/api/py/ai/keys/{ds}").json()
    assert out["current"]["code-reviewer"]["description"].startswith("OpenAI") and out["module_choices"] == {}
    out = alice.delete(f"/api/py/ai/keys/{oa}").json()
    assert out["default"] is None and not out["current"]["code-reviewer"]["own_key"]
    assert alice.delete(f"/api/py/ai/keys/{oa}").status_code == 404


def test_custom_endpoints_must_be_public_https(alice, fake, monkeypatch):
    assert add(alice, "custom", base_url="http://llm.example.com/v1").status_code == 400
    assert add(alice, "custom").status_code == 400                      # no base URL
    monkeypatch.setattr(llm_connectors, "_resolve", lambda host, port: ["10.0.0.7"])
    res = add(alice, "custom", base_url="https://llm.internal.example/v1")
    assert res.status_code == 400 and "private" in res.json()["detail"]

    monkeypatch.setattr(llm_connectors, "_resolve", lambda host, port: ["93.184.216.34"])
    res = add(alice, "custom", base_url="https://router.example.com/v1/chat/completions", label="Router")
    assert res.status_code == 201 and res.json()["key"]["base_url"] == "https://router.example.com/v1"
    assert fake.calls[-1]["host"] == "router.example.com" and fake.calls[-1]["url_host"] == "93.184.216.34"

    # DNS that later points somewhere private is caught on the call itself
    choose(alice, default={"key_id": res.json()["key"]["id"], "model": "my-model"})
    monkeypatch.setattr(llm_connectors, "_resolve", lambda host, port: ["127.0.0.1"])
    with llm_routing.scope(alice.me()["workspace_id"], "workflow-automation"), pytest.raises(RuntimeError, match="private"):
        llm_client.generate_text("hi")


def test_modules_run_on_the_workspace_key(alice, fake, monkeypatch):
    oa = add(alice, "openai").json()["key"]["id"]
    choose(alice, default={"key_id": oa, "model": "gpt-test"}, fallback=False)

    # Workflow AI step
    fake.text = '{"skills": ["Go"], "tools": [], "summary": "ok"}'
    wf = create(alice, defn([trigger(), {"id": "x", "type": "ai.prompt", "config": {"preset": "extract_skills"}}],
                            [("t", "x")]))
    run = run_to_end(alice, wf, input={"text": "I write Go"})
    assert run["status"] == "succeeded", run
    meta = steps_by_id(run)["x"]["meta"]
    assert meta["billed_to"] == "workspace" and meta["provider"] == "openai" and meta["output_tokens"] == 4

    # Code review
    fake.text = json.dumps({"findings": [], "explanation": "clean", "refactoring": [], "unit_tests": ""})
    before = len(fake.calls)
    res = alice.post("/api/py/code-review/run", json={"code": "def f():\n    return 1\n"})
    assert res.status_code == 200, res.text
    assert len(fake.calls) > before and all(c.get("body", {}).get("model") == "gpt-test" for c in fake.calls[before:])

    # Chat: the reply streams from the key, and retrieval (embeddings) runs in the workspace's route
    seen = {}

    def fake_retrieve(**kw):
        seen["route"] = llm_routing.peek()
        return []
    monkeypatch.setattr(chat_router, "retrieve", fake_retrieve)
    fake.text = "chat reply"
    res = alice.post("/api/py/chat", json={"messages": [{"role": "user", "content": "hi"}], "session_id": "sess-byok"})
    assert res.text == "chat reply" and seen["route"].own_key

    # Prompt library on the key
    res = alice.post("/api/py/prompt-playground/execute", json={
        "user_prompt": "hi", "model_config": {"provider": f"key:{oa}", "model": "gpt-test"}})
    assert res.status_code == 200, res.text
    assert res.json()["output_text"] == "chat reply" and res.json()["metrics"]["provider"] == "OpenAI"
    gone = alice.post("/api/py/prompt-playground/execute", json={
        "user_prompt": "hi", "model_config": {"provider": "key:00000000-0000-0000-0000-000000000000", "model": "m"}})
    assert gone.status_code == 409

    # Nothing went to the server's key
    assert not any(c["host"] == "platform" for c in fake.calls)


def test_model_list_and_key_test(alice, fake):
    an = add(alice, "anthropic", key=CLAUDE_KEY).json()["key"]["id"]
    models = alice.get(f"/api/py/ai/keys/{an}/models").json()
    assert models["models"] == [{"id": "claude-opus-5-5", "name": "Claude Opus 5.5"}]
    assert "claude-opus-5-5" in models["suggested"]
    res = alice.post(f"/api/py/ai/keys/{an}/test", json={"model": "claude-opus-5-5"}).json()
    assert res["ok"] and res["reply"] == "hello from Claude"
    fake.status["anthropic"] = 401
    res = alice.post(f"/api/py/ai/keys/{an}/test", json={}).json()
    assert not res["ok"] and "401" in res["error"] and CLAUDE_KEY not in res["error"]
