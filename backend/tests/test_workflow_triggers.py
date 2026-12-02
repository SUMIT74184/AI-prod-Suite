"""
Workflow engine, phase 4 and the phase 3 follow-ups: cron, conditions, data
blocks, workspace tables, email, PDF, secrets, the webhook and schedule
triggers, large step outputs, and live event delivery.
"""

import asyncio
import hashlib
import hmac
import json
import threading
import time
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import select, update

from app import config
from app.core.db import transaction
from app.core.schema import workflow_runs, workflow_schedules
from app.workflow_engine import cron, store
from app.workflow_engine.blocks import email as email_block
from app.workflow_engine.events import hub
from tests.test_workflows import (  # noqa: F401  (fixtures and the fake test.echo block)
    CALLS, _reset_calls, create, defn, drain, echo, fake_net, http_flow, run_to_end, start, steps_by_id, trigger,
)


def node(node_id, type_, **config):
    return {"id": node_id, "type": type_, "name": node_id, "config": config}


def edges(*pairs):
    """("a", "b") or ("cond", "b", "true") -> edge dicts."""
    out = []
    for p in pairs:
        e = {"source": p[0], "target": p[1]}
        if len(p) == 3:
            e["source_handle"] = p[2]
        out.append(e)
    return out


def flow(nodes, edge_list):
    return {"schema_version": 1, "nodes": nodes, "edges": edge_list}


def output(user, run, node_id):
    return user.get(f"/api/py/workflow-runs/{run['id']}/steps/{node_id}").json()["output"]


# ---------------------------------------------------------------------------
# Cron
# ---------------------------------------------------------------------------

UTC = timezone.utc


def test_cron_fields_names_and_aliases():
    c = cron.parse("*/15 9-17 * jan,jul mon-fri")
    assert c.minutes == {0, 15, 30, 45} and c.hours == set(range(9, 18)) and c.months == {1, 7}
    assert c.weekdays == {1, 2, 3, 4, 5}
    assert cron.parse("@daily") == cron.parse("0 0 * * *")
    assert cron.parse("0 0 * * 7").weekdays == {0}            # 7 is Sunday too
    for bad in ("* * *", "60 * * * *", "0 0 32 * *", "0 0 * * funday", "*/0 * * * *", "5-1 * * * *"):
        with pytest.raises(cron.CronError):
            cron.parse(bad)


def test_cron_next_times():
    after = datetime(2026, 12, 2, 10, 7, tzinfo=UTC)                         # a Wednesday
    assert cron.next_after(cron.parse("0 9 * * mon-fri"), "UTC", after) == datetime(2026, 12, 3, 9, 0, tzinfo=UTC)
    assert cron.next_after(cron.parse("*/15 * * * *"), "UTC", after) == datetime(2026, 12, 2, 10, 15, tzinfo=UTC)
    # day-of-month OR day-of-week, as in classic cron
    assert cron.next_after(cron.parse("0 0 13 * fri"), "UTC", after) == datetime(2026, 12, 4, 0, 0, tzinfo=UTC)
    # 9:00 in Kolkata is 3:30 UTC
    assert cron.next_after(cron.parse("0 9 * * *"), "Asia/Kolkata", after) == datetime(2026, 12, 3, 3, 30, tzinfo=UTC)


def test_cron_daylight_saving():
    # 2:30 doesn't exist in New York on 8 March 2026: that day is skipped
    after = datetime(2026, 3, 7, 12, 0, tzinfo=UTC)
    nxt = cron.next_after(cron.parse("30 2 * * *"), "America/New_York", after)
    assert nxt.astimezone(cron.zone("America/New_York")).date().isoformat() == "2026-03-09"
    # 1:30 happens twice on 1 November 2026: it fires once
    times = cron.upcoming(cron.parse("30 1 * * *"), "America/New_York", datetime(2026, 10, 31, 12, tzinfo=UTC), 3)
    days = [t.astimezone(cron.zone("America/New_York")).date().isoformat() for t in times]
    assert days == ["2026-11-01", "2026-11-02", "2026-11-03"]


def test_cron_check_limits():
    cron.check("*/5 * * * *", "UTC")
    with pytest.raises(cron.CronError, match="every 5 minutes"):
        cron.check("* * * * *", "UTC")
    with pytest.raises(cron.CronError, match="time zone"):
        cron.check("0 9 * * *", "Mars/Olympus")
    with pytest.raises(cron.CronError, match="never runs"):
        cron.check("0 0 31 feb *", "UTC")


# ---------------------------------------------------------------------------
# Conditions
# ---------------------------------------------------------------------------

def branch_flow(operator="greater_than", compare_to=5):
    return flow([trigger([{"name": "score", "type": "number"}]),
                 node("check", "logic.condition", value="{{trigger.score}}", operator=operator, compare_to=compare_to),
                 echo("yes", value="high"), echo("yes_after"), echo("no", value="low"),
                 echo("join", value="{{run.id}}")],
                edges(("t", "check"), ("check", "yes", "true"), ("yes", "yes_after"), ("check", "no", "false"),
                      ("yes_after", "join"), ("no", "join")))


@pytest.mark.parametrize("score,ran,skipped", [(9, {"yes", "yes_after"}, {"no"}), (2, {"no"}, {"yes", "yes_after"})])
def test_condition_takes_one_branch_and_the_join_still_runs(alice, score, ran, skipped):
    wf = create(alice, branch_flow())
    run = run_to_end(alice, wf, input={"score": score})
    steps = steps_by_id(run)
    assert run["status"] == "succeeded", run
    assert {n for n in ("yes", "yes_after", "no") if steps[n]["status"] == "succeeded"} == ran
    assert {n for n in ("yes", "yes_after", "no") if steps[n]["status"] == "skipped"} == skipped
    assert steps["join"]["status"] == "succeeded"
    assert output(alice, run, "check")["result"] is (score > 5)


def test_condition_edges_must_name_their_exit(alice):
    from app.workflow_engine import validator
    d = flow([trigger(), node("c", "logic.condition", value="x", operator="is_not_empty"), echo("a")],
             edges(("t", "c"), ("c", "a")))
    assert "Yes or No exit" in json.dumps(validator.validate(d))
    d = flow([trigger(), echo("a")], edges(("t", "a", "true")))
    assert "Only a condition" in json.dumps(validator.validate(d))
    d = flow([trigger(), node("c", "logic.condition", value="x", operator="equals")], edges(("t", "c")))
    assert "Say what to compare with" in json.dumps(validator.validate(d))


def test_a_reference_to_a_skipped_step_fails_clearly(alice):
    wf = create(alice, flow([trigger([{"name": "score", "type": "number"}]),
                             node("check", "logic.condition", value="{{trigger.score}}", operator="greater_than",
                                  compare_to=5),
                             echo("yes", value="high"), echo("no", value="low"),
                             echo("join", value="{{steps.yes.output.value}}")],
                            edges(("t", "check"), ("check", "yes", "true"), ("check", "no", "false"),
                                  ("yes", "join"), ("no", "join"))))
    run = run_to_end(alice, wf, input={"score": 1})
    assert run["status"] == "failed" and "steps.yes.output is empty" in run["error"], run["error"]


# ---------------------------------------------------------------------------
# Transform and validate
# ---------------------------------------------------------------------------

def test_transform_builds_objects_and_filters_lists(alice):
    people = [{"name": "Ada", "score": 9, "team": "a"}, {"name": "Bo", "score": 3, "team": "b"},
              {"name": "Cy", "score": 7, "team": "a"}]
    wf = create(alice, flow([trigger(), echo("src", value=people),
                             node("obj", "data.transform", fields={"who": "{{trigger.text}}", "first": "{{steps.src.output.value.0.name}}"}),
                             node("top", "data.transform", mode="list", items="{{steps.src.output.value}}",
                                  where_field="score", operator="at_least", compare_to=5, pick=["name"], limit=5)],
                            edges(("t", "src"), ("src", "obj"), ("src", "top"))))
    run = run_to_end(alice, wf)
    assert run["status"] == "succeeded", run
    assert output(alice, run, "obj") == {"who": "hello", "first": "Ada"}
    assert output(alice, run, "top") == {"items": [{"name": "Ada"}, {"name": "Cy"}], "count": 2}


def test_validate_stops_bad_data(alice):
    rules = {"type": "object", "required": ["email"], "properties": {"email": {"type": "string", "format": "email"},
                                                                     "age": {"type": "integer", "minimum": 18}}}
    wf = create(alice, flow([trigger([{"name": "email", "type": "text", "required": False},
                                      {"name": "age", "type": "number", "required": False}]),
                             node("v", "data.validate", value="{{trigger}}", json_schema=rules), echo("after")],
                            edges(("t", "v"), ("v", "after"))))
    ok = run_to_end(alice, wf, input={"email": "a@b.co", "age": 30})
    assert ok["status"] == "succeeded"
    bad = run_to_end(alice, wf, input={"age": 12})
    assert bad["status"] == "failed" and "doesn't match the rules" in bad["error"] and "age" in bad["error"]
    assert steps_by_id(bad)["after"]["status"] == "skipped"
    from app.workflow_engine import validator
    broken = flow([trigger(), node("v", "data.validate", json_schema={"type": "nope"})], edges(("t", "v")))
    assert "valid JSON Schema" in json.dumps(validator.validate(broken))


# ---------------------------------------------------------------------------
# Workspace tables
# ---------------------------------------------------------------------------

def test_tables_save_read_and_upsert_by_key(alice, bob):
    save = flow([trigger([{"name": "name", "type": "text"}, {"name": "score", "type": "number"}]),
                 node("save", "data.store_write", table="people", key="{{trigger.name}}",
                      data={"name": "{{trigger.name}}", "score": "{{trigger.score}}"})],
                edges(("t", "save")))
    wf = create(alice, save)
    for name, score in (("ada", 9), ("bo", 3), ("ada", 10)):
        assert run_to_end(alice, wf, input={"name": name, "score": score})["status"] == "succeeded"

    read = create(alice, flow([trigger(), node("r", "data.store_read", table="people", where_field="score",
                                               operator="greater_than", compare_to=5)], edges(("t", "r"))), name="R")
    run = run_to_end(alice, read)
    out = output(alice, run, "r")
    assert out["count"] == 1 and out["first"] == {"name": "ada", "score": 10}      # replaced, not added

    tables = alice.get("/api/py/workflow-tables").json()["items"]
    assert tables == [{"name": "people", "rows": 2, "updated_at": tables[0]["updated_at"]}]
    assert bob.get("/api/py/workflow-tables").json()["items"] == []
    assert bob.get("/api/py/workflow-tables/people/rows").json()["items"] == []
    rows = alice.get("/api/py/workflow-tables/people/rows").json()["items"]
    assert alice.delete(f"/api/py/workflow-tables/people/rows/{rows[0]['id']}").status_code == 200
    assert alice.delete("/api/py/workflow-tables/people").json()["rows"] == 1


def test_a_repeated_save_step_does_not_duplicate_rows(alice):
    ws = alice.me()["workspace_id"]
    first = store.write_row(ws, "log", {"n": 1}, None, "run-1:save")
    again = store.write_row(ws, "log", {"n": 1}, None, "run-1:save")      # same step after a crash
    other = store.write_row(ws, "log", {"n": 1}, None, "run-2:save")
    assert first["inserted"] and not again["inserted"] and first["id"] == again["id"]
    assert other["inserted"] and len(store.read_rows(ws, "log")) == 2


def test_table_limits(alice, monkeypatch):
    monkeypatch.setattr(store, "MAX_ROWS_PER_WORKSPACE", 2)
    wf = create(alice, flow([trigger(), node("save", "data.store_write", table="t1", data={"x": "{{trigger.text}}"})],
                            edges(("t", "save"))))
    assert run_to_end(alice, wf)["status"] == "succeeded"
    assert run_to_end(alice, wf)["status"] == "succeeded"
    run = run_to_end(alice, wf)
    assert run["status"] == "failed" and "2 rows at most" in run["error"]


# ---------------------------------------------------------------------------
# Email
# ---------------------------------------------------------------------------

@pytest.fixture
def smtp(monkeypatch):
    monkeypatch.setattr(config, "SMTP_HOST", "smtp.example.com")
    monkeypatch.setattr(config, "SMTP_FROM", "Workflows <bot@example.com>")
    sent = []
    monkeypatch.setattr(email_block, "_send", lambda msg: sent.append(msg))
    return sent


def email_flow(alice, to="ada@example.com, bo@example.com", **extra):
    return create(alice, flow([trigger(), node("mail", "action.send_email", to=to, subject="Hi {{trigger.text}}",
                                               body="# Result\n\n**{{trigger.text}}**", **extra)],
                              edges(("t", "mail"))))


def test_email_is_sent_as_text_and_html(alice, smtp):
    run = run_to_end(alice, email_flow(alice))
    assert run["status"] == "succeeded", run
    msg = smtp[0]
    assert msg["To"] == "ada@example.com, bo@example.com" and msg["Subject"] == "Hi hello"
    assert run["id"] in msg["Message-ID"] and msg["X-Workflow-Run"] == run["id"]
    html = msg.get_body(("html",)).get_content()
    assert "<h1>Result</h1>" in html and "<strong>hello</strong>" in html
    assert steps_by_id(run)["mail"]["meta"]["recipients"] == 2


def test_email_limits_and_bad_addresses(alice, smtp, monkeypatch):
    from app.workflow_engine import validator
    d = flow([trigger(), node("m", "action.send_email", to="not-an-address")], edges(("t", "m")))
    assert "Not an email address" in json.dumps(validator.validate(d))
    res = start(alice, email_flow(alice, to=", ".join(f"p{i}@example.com" for i in range(11))))
    assert res.status_code == 422 and "10 addresses at most" in json.dumps(res.json())
    monkeypatch.setattr(config, "WORKFLOW_MAX_EMAILS_PER_DAY", 3)
    wf = email_flow(alice)
    assert run_to_end(alice, wf)["status"] == "succeeded"           # 2 of 3
    run = run_to_end(alice, wf)
    assert run["status"] == "failed" and "limit of 3 emails" in run["error"]


def test_email_without_smtp_is_unavailable(alice):
    wf = email_flow(alice)
    res = start(alice, wf)
    assert res.status_code == 422 and "isn't set up on this server" in json.dumps(res.json())


# ---------------------------------------------------------------------------
# PDF export
# ---------------------------------------------------------------------------

def test_export_pdf_makes_a_downloadable_file(alice, bob):
    wf = create(alice, flow([trigger(), node("pdf", "output.export_pdf", title="Report for {{trigger.text}}",
                                             content="# Summary\n\n" + "Lots of text. " * 600, filename="my report")],
                            edges(("t", "pdf"))))
    run = run_to_end(alice, wf)
    assert run["status"] == "succeeded", run
    out = output(alice, run, "pdf")
    assert out["name"] == "my report.pdf" and out["pages"] >= 2
    res = alice.get(f"/api/py/workflow-files/{out['file_id']}")
    assert res.status_code == 200 and res.content.startswith(b"%PDF") and res.headers["content-type"] == "application/pdf"
    assert bob.get(f"/api/py/workflow-files/{out['file_id']}").status_code == 404


# ---------------------------------------------------------------------------
# Secrets
# ---------------------------------------------------------------------------

TOKEN = "tok_live_9f8e7d6c5b4a"


def test_secrets_are_stored_encrypted_and_never_returned(alice, bob):
    assert alice.request("PUT", "/api/py/workflow-secrets/API_TOKEN", json={"value": TOKEN}).json() == \
        {"name": "API_TOKEN", "created": True}
    assert alice.request("PUT", "/api/py/workflow-secrets/API_TOKEN", json={"value": TOKEN}).json()["created"] is False
    listed = alice.get("/api/py/workflow-secrets").json()
    assert TOKEN not in json.dumps(listed) and listed["items"][0]["name"] == "API_TOKEN"
    assert bob.get("/api/py/workflow-secrets").json()["items"] == []
    assert alice.request("PUT", "/api/py/workflow-secrets/api_token", json={"value": "x"}).status_code == 400
    from app.core.schema import audit_events, workflow_secrets
    with transaction() as conn:
        stored = conn.execute(select(workflow_secrets.c.value_encrypted)).scalar_one()
        audit = json.dumps([r for r in conn.execute(select(audit_events.c.details)).scalars()])
    assert TOKEN not in stored and TOKEN not in audit


def test_secrets_reach_http_but_are_masked_everywhere_else(alice, fake_net):
    sent, responses = fake_net
    alice.request("PUT", "/api/py/workflow-secrets/API_TOKEN", json={"value": TOKEN})
    responses["api.example.com"] = httpx.Response(200, json={"echo": f"Bearer {TOKEN}"})
    wf = create(alice, flow([trigger(), {"id": "call", "type": "action.http_request", "config": {
        "method": "POST", "url": "https://api.example.com/x", "headers": {"Authorization": "Bearer {{secrets.API_TOKEN}}"},
        "body": {"q": "{{trigger.text}}"}}}], edges(("t", "call"))))
    run = run_to_end(alice, wf)
    assert run["status"] == "succeeded", run
    assert sent[0].headers["authorization"] == f"Bearer {TOKEN}"                    # the real value went out
    step = alice.get(f"/api/py/workflow-runs/{run['id']}/steps/call").json()
    assert TOKEN not in json.dumps(step) and "••••••" in json.dumps(step["input"], ensure_ascii=False)
    assert "••••••" in json.dumps(step["output"], ensure_ascii=False)
    events = alice.client.get(f"/api/py/workflow-runs/{run['id']}/events", headers=alice.headers()).text
    assert TOKEN not in events


def test_secrets_only_where_allowed_and_must_exist(alice):
    ai = flow([trigger(), {"id": "x", "type": "ai.prompt", "config": {"preset": "summarize",
                                                                        "input": "{{secrets.API_TOKEN}}"}}],
              edges(("t", "x")))
    wf = create(alice, ai)
    res = start(alice, wf)
    assert res.status_code == 422 and "only be used in an HTTP request" in json.dumps(res.json())

    http = flow([trigger(), {"id": "c", "type": "action.http_request", "config": {
        "url": "https://api.example.com/{{secrets.MISSING}}"}}], edges(("t", "c")))
    wf = create(alice, http, name="H")
    res = start(alice, wf)
    assert res.status_code == 422 and "no secret called MISSING" in json.dumps(res.json())


def test_deleting_a_secret_in_use_needs_force(alice):
    alice.request("PUT", "/api/py/workflow-secrets/API_TOKEN", json={"value": TOKEN})
    create(alice, flow([trigger(), {"id": "c", "type": "action.http_request", "config": {
        "url": "https://api.example.com/", "headers": {"X-Key": "{{secrets.API_TOKEN}}"}}}], edges(("t", "c"))),
        name="Uses it")
    res = alice.delete("/api/py/workflow-secrets/API_TOKEN")
    assert res.status_code == 409 and res.json()["detail"]["used_by"] == ["Uses it"]
    assert alice.delete("/api/py/workflow-secrets/API_TOKEN?force=true").status_code == 200
    assert alice.get("/api/py/workflow-secrets").json()["items"] == []


# ---------------------------------------------------------------------------
# Webhook trigger
# ---------------------------------------------------------------------------

def webhook_flow(alice, **trigger_cfg):
    wf = create(alice, flow([node("t", "trigger.webhook", **trigger_cfg), echo("a", value="{{trigger.body.order}}")],
                            edges(("t", "a"))), name="Hooked")
    assert alice.post(f"/api/py/workflows/{wf}/publish").status_code == 200
    return wf


def call(client, url, body=b'{"order": 42}', headers=None):
    path = url.split("://", 1)[1].split("/", 1)[1]
    return client.post("/" + path, content=body, headers={"content-type": "application/json", **(headers or {})})


def test_webhook_url_starts_the_published_version(alice, client):
    wf = webhook_flow(alice)
    hook = alice.post(f"/api/py/workflows/{wf}/hook").json()
    assert hook["enabled"] and hook["url"].endswith(hook["token_hint"])
    assert "url" not in alice.get(f"/api/py/workflows/{wf}/hook").json()        # shown once

    res = call(client, hook["url"] + "?ref=x", headers={"X-Github-Event": "push", "Idempotency-Key": "d1"})
    assert res.status_code == 202, res.text
    assert call(client, hook["url"], headers={"Idempotency-Key": "d1"}).json()["run_id"] == res.json()["run_id"]
    drain()
    run = alice.get(f"/api/py/workflow-runs/{res.json()['run_id']}").json()
    assert run["status"] == "succeeded" and run["source"] == "webhook" and run["version"] == 1
    assert output(alice, run, "a")["value"] == 42
    t = output(alice, run, "t")
    assert t["query"] == {"ref": "x"} and t["headers"]["x-github-event"] == "push"
    assert alice.get(f"/api/py/workflows/{wf}/hook").json()["last_called_at"]

    # Rotating the URL retires the old one; deleting turns it off
    new = alice.post(f"/api/py/workflows/{wf}/hook").json()
    assert call(client, hook["url"]).status_code == 404 and call(client, new["url"]).status_code == 202
    assert alice.delete(f"/api/py/workflows/{wf}/hook").status_code == 200
    assert call(client, new["url"]).status_code == 404


def test_webhook_refuses_when_not_ready(alice, client):
    wf = create(alice, flow([node("t", "trigger.webhook"), echo("a")], edges(("t", "a"))))
    hook = alice.post(f"/api/py/workflows/{wf}/hook").json()
    assert call(client, hook["url"]).status_code == 409                          # not published
    alice.request("PUT", f"/api/py/workflows/{wf}", json={"definition": flow([trigger(), echo("a")], edges(("t", "a")))})
    alice.post(f"/api/py/workflows/{wf}/publish")
    assert "doesn't start from a webhook" in call(client, hook["url"]).text
    assert call(client, hook["url"][:-3] + "abc").status_code == 404
    assert call(client, hook["url"].replace("/workflow-hooks/", "/workflow-hooks/x"), body=b"{").status_code == 404


def test_webhook_signature(alice, client):
    alice.request("PUT", "/api/py/workflow-secrets/HOOK_KEY", json={"value": "s3cret-signing-key"})
    wf = webhook_flow(alice, require_signature=True, signature_secret="HOOK_KEY")
    url = alice.post(f"/api/py/workflows/{wf}/hook").json()["url"]
    body = b'{"order": 7}'
    sig = "sha256=" + hmac.new(b"s3cret-signing-key", body, hashlib.sha256).hexdigest()
    assert call(client, url, body).status_code == 401
    assert call(client, url, body, {"X-Signature-256": "sha256=00"}).status_code == 401
    res = call(client, url, body, {"X-Signature-256": sig})
    assert res.status_code == 202
    drain()
    run = alice.get(f"/api/py/workflow-runs/{res.json()['run_id']}").json()
    assert "x-signature-256" not in output(alice, run, "t")["headers"]


def test_webhook_rate_limit(alice, client, monkeypatch):
    from app.routers import workflows as router
    monkeypatch.setattr(router, "HOOK_RATE_PER_MIN", 2)
    monkeypatch.setattr(config, "WORKFLOW_MAX_ACTIVE_RUNS", 50)
    router._hook_calls.clear()
    url = alice.post(f"/api/py/workflows/{webhook_flow(alice)}/hook").json()["url"]
    assert [call(client, url).status_code for _ in range(3)] == [202, 202, 429]


# ---------------------------------------------------------------------------
# Schedule trigger
# ---------------------------------------------------------------------------

def schedule_flow(alice, expr="0 9 * * *", tz="UTC"):
    wf = create(alice, flow([node("t", "trigger.schedule", cron=expr, timezone=tz), echo("a", value="{{trigger.scheduled_for}}")],
                            edges(("t", "a"))), name="Daily")
    assert alice.post(f"/api/py/workflows/{wf}/publish").status_code == 200, "publish"
    return wf


def test_publishing_a_schedule_and_firing_it(alice):
    wf = schedule_flow(alice)
    sched = alice.get(f"/api/py/workflows/{wf}/schedule").json()["schedule"]
    assert sched["enabled"] and sched["next_run_at"] and len(sched["upcoming"]) == 3
    due = datetime.fromisoformat(sched["next_run_at"])

    assert store.fire_due_schedules(now=due - timedelta(seconds=1)) == []       # not yet
    fired = store.fire_due_schedules(now=due + timedelta(seconds=5))
    assert len(fired) == 1
    assert store.fire_due_schedules(now=due + timedelta(seconds=6)) == []       # moved on to tomorrow
    assert datetime.fromisoformat(alice.get(f"/api/py/workflows/{wf}/schedule").json()["schedule"]["next_run_at"]) \
        == due + timedelta(days=1)
    drain()
    run = alice.get(f"/api/py/workflow-runs/{fired[0]}").json()
    assert run["status"] == "succeeded" and run["source"] == "schedule"
    assert output(alice, run, "a")["value"] == due.isoformat()


def test_missed_schedules_fire_once(alice):
    wf = schedule_flow(alice, "0 * * * *")
    due = datetime.fromisoformat(alice.get(f"/api/py/workflows/{wf}/schedule").json()["schedule"]["next_run_at"])
    later = due + timedelta(hours=5, minutes=10)                                  # the server was down for 5 h
    assert len(store.fire_due_schedules(now=later)) == 1
    nxt = store.get_schedule(wf)["next_run_at"]
    assert nxt > later and nxt - later < timedelta(hours=1)


def test_pause_resume_and_unpublishing_the_schedule(alice):
    wf = schedule_flow(alice)
    paused = alice.request("PUT", f"/api/py/workflows/{wf}/schedule", json={"enabled": False}).json()["schedule"]
    assert paused["enabled"] is False and paused["next_run_at"] is None
    assert store.fire_due_schedules(now=datetime.now(UTC) + timedelta(days=2)) == []
    # Republishing keeps it paused
    alice.post(f"/api/py/workflows/{wf}/publish")
    assert alice.get(f"/api/py/workflows/{wf}/schedule").json()["schedule"]["enabled"] is False
    assert alice.request("PUT", f"/api/py/workflows/{wf}/schedule", json={"enabled": True}).json()["schedule"]["enabled"]

    # A version without a schedule trigger removes the schedule
    alice.request("PUT", f"/api/py/workflows/{wf}", json={"definition": flow([trigger(), echo("a")], edges(("t", "a")))})
    alice.post(f"/api/py/workflows/{wf}/publish")
    assert alice.get(f"/api/py/workflows/{wf}/schedule").json() == {"schedule": None}
    assert alice.request("PUT", f"/api/py/workflows/{wf}/schedule", json={"enabled": True}).status_code == 404


def test_a_schedule_over_the_limit_is_skipped_not_queued(alice, monkeypatch):
    monkeypatch.setattr(config, "WORKFLOW_MAX_ACTIVE_RUNS", 1)
    wf = schedule_flow(alice)
    start(alice, wf, input={})                                                  # one run already going
    due = store.get_schedule(wf)["next_run_at"]
    assert store.fire_due_schedules(now=due + timedelta(seconds=1)) == []
    assert "runs were already going" in store.get_schedule(wf)["last_error"]


def test_invalid_schedules_are_refused_at_publish(alice):
    wf = create(alice, flow([node("t", "trigger.schedule", cron="* * * * *"), echo("a")], edges(("t", "a"))))
    res = alice.post(f"/api/py/workflows/{wf}/publish")
    assert res.status_code == 422 and "every 5 minutes" in json.dumps(res.json())


# ---------------------------------------------------------------------------
# Large outputs, and live events
# ---------------------------------------------------------------------------

def test_large_outputs_go_to_a_file_and_still_flow_downstream(alice):
    big = "x" * 400_000
    wf = create(alice, flow([trigger(), echo("big", value=big),
                             node("size", "data.transform", fields={"copy": "{{steps.big.output.value}}"})],
                            edges(("t", "big"), ("big", "size"))))
    run = run_to_end(alice, wf)
    assert run["status"] == "succeeded", run
    step = alice.get(f"/api/py/workflow-runs/{run['id']}/steps/big").json()
    assert step["output_truncated"] and step["output_size"] > 400_000 and len(json.dumps(step["output"])) < 5000
    full = alice.get(f"/api/py/workflow-runs/{run['id']}/steps/big/output").json()
    assert full["value"] == big
    assert alice.get(f"/api/py/workflow-runs/{run['id']}/steps/size/output").json()["copy"] == big

    # Retrying from a later failure reuses the stored big output, copied for the new run
    retry_src = create(alice, flow([trigger(), echo("big", value=big), echo("boom", fail_times=1, retryable=False)],
                                   edges(("t", "big"), ("big", "boom"))), name="Retry")
    failed = run_to_end(alice, retry_src)
    new_id = alice.post(f"/api/py/workflow-runs/{failed['id']}/retry").json()["run_id"]
    drain()
    assert alice.get(f"/api/py/workflow-runs/{new_id}/steps/big/output").json()["value"] == big


def test_event_hub_wakes_a_waiting_stream():
    from app.workflow_engine.events import FALLBACK_S
    ws_run = {}

    async def go():
        sub = hub.subscribe("00000000-0000-0000-0000-000000000001")
        assert hub.connected.wait(5), "listener didn't connect"
        t0 = time.monotonic()
        threading.Timer(0.2, lambda: _notify("00000000-0000-0000-0000-000000000001")).start()
        woke = await sub.wait(timeout=FALLBACK_S)
        sub.close()
        ws_run["woke"], ws_run["after"] = woke, time.monotonic() - t0

    asyncio.run(go())
    assert ws_run["woke"] and ws_run["after"] < 2


def _notify(run_id: str) -> None:
    from sqlalchemy import func
    with transaction() as conn:
        conn.execute(select(func.pg_notify(store.NOTIFY_CHANNEL, run_id)))
