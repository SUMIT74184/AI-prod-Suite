"""
Prompt Library ↔ Workflows: the live version, usage, and the library prompt block.
"""

from app.workflow_engine.blocks import ai as ai_block
from tests.test_workflows import create, defn, echo, run_to_end, steps_by_id, trigger
from tests.test_workspaces import join, make_team

BASE = "/api/py/prompt-playground"


def new_prompt(user, user_prompt="Summarize {{text}} for {{audience}}.", system="You are brief.") -> str:
    res = user.post(f"{BASE}/prompts", json={"name": "Summarizer", "user_prompt": user_prompt, "system_prompt": system})
    assert res.status_code == 200, res.text
    return res.json()["id"]


def add_version(user, pid, user_prompt, system="You are brief."):
    res = user.post(f"{BASE}/prompts/{pid}/versions", json={"user_prompt": user_prompt, "system_prompt": system})
    assert res.status_code == 200, res.text
    return res.json()


def library_step(pid, version=None, **variables):
    return {"id": "lib", "type": "ai.library_prompt", "name": "Library",
            "config": {"prompt_id": pid, "version": version, "variables": variables}}


def fake_model(monkeypatch, reply="done"):
    seen = []

    def fake_llm(prompt, cancel, model="", timeout=90.0, system="", usage=None):
        seen.append({"prompt": prompt, "system": system})
        return reply

    monkeypatch.setattr(ai_block, "generate_text_cancellable", fake_llm)
    return seen


def test_live_version_follows_latest_until_an_editor_pins_one(alice):
    pid = new_prompt(alice)
    p = add_version(alice, pid, "v2 {{text}}")
    assert p["latest_version"] == 2 and p["live_version"] == 2 and p["pinned_live"] is False

    p = alice.request("PUT", f"{BASE}/prompts/{pid}/live", json={"version": 1}).json()
    assert p["live_version"] == 1 and p["pinned_live"] is True
    assert add_version(alice, pid, "v3 {{text}}")["live_version"] == 1     # a new version doesn't go live by itself

    assert alice.request("PUT", f"{BASE}/prompts/{pid}/live", json={"version": 9}).status_code == 404
    p = alice.request("PUT", f"{BASE}/prompts/{pid}/live", json={"version": None}).json()
    assert p["live_version"] == 3 and p["pinned_live"] is False


def test_live_version_needs_an_editor_of_the_same_workspace(alice, bob):
    pid = new_prompt(alice)
    assert bob.request("PUT", f"{BASE}/prompts/{pid}/live", json={"version": 1}).status_code == 404   # another workspace
    team = make_team(alice)
    res = alice.post(f"{BASE}/prompts", json={"name": "Team", "user_prompt": "x"}, workspace=team)
    team_pid = res.json()["id"]
    join(alice, team, bob, "bob@example.com", role="viewer")
    assert bob.request("PUT", f"{BASE}/prompts/{team_pid}/live", json={"version": 1}, workspace=team).status_code == 403
    assert bob.get(f"{BASE}/prompts/{team_pid}/usage", workspace=team).status_code == 200


def test_step_fills_variables_and_runs_the_live_or_pinned_version(alice, monkeypatch):
    seen = fake_model(monkeypatch, reply="Short summary")
    pid = new_prompt(alice)
    wf = create(alice, defn([trigger(), library_step(pid, text="{{trigger.text}}", audience="managers"),
                             echo("use", value="{{steps.lib.output.text}}")], [("t", "lib"), ("lib", "use")]))
    run = run_to_end(alice, wf, input={"text": "the Q3 report"})
    assert run["status"] == "succeeded", run
    assert seen[-1] == {"prompt": "Summarize the Q3 report for managers.", "system": "You are brief."}
    assert steps_by_id(run)["lib"]["meta"]["prompt_version"] == 1
    assert alice.get(f"/api/py/workflow-runs/{run['id']}/steps/use").json()["output"]["value"] == "Short summary"

    # Live follows the library: a new version is used on the next run without touching the workflow
    add_version(alice, pid, "TL;DR of {{text}} for {{audience}}")
    run = run_to_end(alice, wf, input={"text": "the Q3 report"})
    assert seen[-1]["prompt"] == "TL;DR of the Q3 report for managers"

    # Pinned: always version 1
    pinned = create(alice, defn([trigger(), library_step(pid, version=1, text="{{trigger.text}}", audience="x")],
                                [("t", "lib")]))
    run_to_end(alice, pinned, input={"text": "y"})
    assert seen[-1]["prompt"] == "Summarize y for x."


def test_step_errors_are_clear(alice, monkeypatch):
    fake_model(monkeypatch)
    pid = new_prompt(alice)
    wf = create(alice, defn([trigger(), library_step(pid, text="{{trigger.text}}")], [("t", "lib")]))
    run = run_to_end(alice, wf)
    assert run["status"] == "failed" and "Fill in the prompt's variables: audience" in run["error"]

    alice.delete(f"{BASE}/prompts/{pid}")
    wf = create(alice, defn([trigger(), library_step(pid, text="a", audience="b")], [("t", "lib")]))
    run = run_to_end(alice, wf)
    assert run["status"] == "failed" and "was deleted" in run["error"]

    no_prompt = defn([trigger(), {"id": "lib", "type": "ai.library_prompt", "config": {}}], [("t", "lib")])
    res = alice.post("/api/py/workflows", json={"name": "x", "definition": no_prompt})
    wid = res.json()["id"]
    problems = alice.post(f"/api/py/workflows/{wid}/validate", json={}).json()
    assert "Choose a prompt from the library." in str(problems)


def test_a_prompt_from_another_workspace_is_never_used(alice, bob, monkeypatch):
    seen = fake_model(monkeypatch)
    pid = new_prompt(alice)
    wf = create(bob, defn([trigger(), library_step(pid, text="a", audience="b")], [("t", "lib")]))
    run = run_to_end(bob, wf)
    assert run["status"] == "failed" and "was deleted" in run["error"] and not seen


def test_json_output_and_usage(alice, monkeypatch):
    seen = fake_model(monkeypatch, reply='```json\n{"sentiment": "positive"}\n```')
    pid = new_prompt(alice, user_prompt="Rate {{text}}")
    step = library_step(pid, text="{{trigger.text}}")
    step["config"]["output_format"] = "json"
    wf = create(alice, defn([trigger(), step, echo("use", value="{{steps.lib.output.sentiment}}")],
                            [("t", "lib"), ("lib", "use")]), name="Rater")
    run = run_to_end(alice, wf, input={"text": "great"})
    assert run["status"] == "succeeded", run
    assert "one JSON object" in seen[-1]["system"]

    usage = alice.get(f"{BASE}/prompts/{pid}/usage").json()
    assert [u["name"] for u in usage] == ["Rater"] and usage[0]["versions"] == [None]
    other = new_prompt(alice)
    assert alice.get(f"{BASE}/prompts/{other}/usage").json() == []
