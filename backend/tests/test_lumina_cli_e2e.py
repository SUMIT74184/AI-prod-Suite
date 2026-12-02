"""
End to end: the real `lumina` CLI (frontend/bin/lumina.mjs) against this
backend, served on a local port, with a scripted reviewer instead of a model.

Covers login, whoami, review (files), diff (with the server asking the CLI to
read a file), output formats, --fail-on, fix (reusing the last review), history,
doctor and logout. Skipped when Node.js isn't installed.
"""

import json
import os
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path

import pytest

from tests.test_lumina_cli_api import fake_review  # noqa: F401  (fixture)

CLI = Path(__file__).resolve().parents[2] / "frontend" / "bin" / "lumina.mjs"
pytestmark = pytest.mark.skipif(shutil.which("node") is None or shutil.which("git") is None,
                                reason="needs node and git")


@pytest.fixture(scope="module")
def server(app):
    import uvicorn
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    deadline = time.time() + 15
    while not srv.started:
        if time.time() > deadline:
            raise RuntimeError("test server did not start")
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    srv.should_exit = True
    thread.join(timeout=5)


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "calc-project"
    root.mkdir()
    (root / "calc.py").write_text("def div(a, b):\n    return a // b\n")
    for args in (["init", "-q"], ["config", "user.email", "t@example.com"], ["config", "user.name", "T"],
                 ["add", "."], ["commit", "-qm", "init"]):
        subprocess.run(["git", *args], cwd=root, check=True)
    (root / "calc.py").write_text("def div(a, b):\n    return a / b\n")
    return root


@pytest.fixture
def lumina(server, tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    env = {"PATH": os.environ["PATH"], "HOME": str(home), "XDG_CONFIG_HOME": str(home / ".config"),
           "NO_COLOR": "1", "FORCE_COLOR": "0"}

    def run(*args, cwd, stdin=None, extra_env=None):
        return subprocess.run(["node", str(CLI), *args], cwd=cwd, input=stdin, capture_output=True, text=True,
                              env={**env, **(extra_env or {})}, timeout=60)
    run.home = home
    return run


def test_full_cli_workflow(lumina, server, repo, alice, fake_review):  # noqa: F811
    token = alice.post("/api/py/tokens", json={"name": "e2e"}).json()["token"]

    # Not logged in, no key: a clear message, exit code 2
    r = lumina("review", ".", cwd=repo)
    assert r.returncode == 2 and "not logged in" in r.stderr

    # login --with-token
    r = lumina("login", "--server", server, "--app-url", "http://app.test", "--with-token", cwd=repo, stdin=token)
    assert r.returncode == 0, r.stderr
    assert "Logged in as" in r.stdout and "Reviews will use:" in r.stdout
    cfg = repo.parent / "home" / ".config" / "lumina" / "config.json"
    assert json.loads(cfg.read_text())["token"] == token and (cfg.stat().st_mode & 0o777) == 0o600

    r = lumina("whoami", cwd=repo)
    assert r.returncode == 0 and "(owner)" in r.stdout and token not in r.stdout

    # review: findings, saved link, --fail-on, markdown + tests files
    r = lumina("review", "calc.py", "--fail-on", "high", "-o", "review.md", "--tests", "test_calc.py", cwd=repo)
    assert r.returncode == 1, r.stderr                      # a high finding → exit 1
    assert "Health 88/100" in r.stdout and "Division by zero" in r.stdout and "lumina fix calc.py" in r.stdout
    assert "http://app.test/modules/code-reviewer?sessionId=" in r.stdout
    assert (repo / "review.md").read_text().startswith("# Lumina review: calc.py")
    assert (repo / "test_calc.py").read_text().startswith("def test_div")

    # --only filters before --fail-on is checked; JSON goes to stdout
    r = lumina("review", "calc.py", "--only", "quality", "--fail-on", "high", "--format", "json", "--no-save", "-q", cwd=repo)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert [f["agent"] for f in out["findings"]] == ["quality"] and out["conversation_id"] is None

    # diff: the server asks for calc.py, the CLI reads it locally and the review finishes
    r = lumina("diff", "--format", "sarif", cwd=repo)
    assert r.returncode == 0, r.stderr
    sarif = json.loads(r.stdout)
    assert sarif["version"] == "2.1.0" and sarif["runs"][0]["results"][0]["level"] == "error"
    assert any("+++ b/calc.py" in p for p in fake_review["context"])
    assert "return a / b" in fake_review["review"][-1]["prompt"]

    # fix: reuses the last review (files unchanged) and applies the patch
    before = len(fake_review["review"])
    r = lumina("fix", "calc.py", "--yes", cwd=repo)
    assert r.returncode == 0, r.stderr + r.stdout
    assert "1 applied" in r.stdout and len(fake_review["review"]) == before
    assert (repo / "calc.py").read_text() == "def div(a, b):\n    return a / b if b else 0\n"

    # history lists the saved reviews and shows one
    r = lumina("history", "--format", "json", cwd=repo)
    items = json.loads(r.stdout)
    assert items and items[0]["title"].startswith("CLI · calc-project")
    r = lumina("history", items[0]["id"], cwd=repo)
    assert r.returncode == 0 and "Health" in r.stdout

    # doctor is happy
    r = lumina("doctor", cwd=repo)
    assert r.returncode == 0, r.stdout
    assert "Everything looks good." in r.stdout

    # logout revokes the token on the server
    r = lumina("logout", cwd=repo)
    assert r.returncode == 0 and "Token revoked." in r.stdout
    assert "token" not in json.loads(cfg.read_text())
    assert alice.get("/api/py/tokens").json() == []


def test_project_rules_and_init(lumina, server, repo, alice, fake_review):  # noqa: F811
    token = alice.post("/api/py/tokens", json={"name": "e2e"}).json()["token"]
    env = {"LUMINA_TOKEN": token, "LUMINA_SERVER": server}

    r = lumina("init", cwd=repo, extra_env=env)
    assert r.returncode == 0 and (repo / ".lumina.yml").exists()
    assert lumina("init", cwd=repo, extra_env=env).returncode == 2          # won't overwrite

    (repo / ".lumina.yml").write_text("fail_on: low\nrules:\n  - Every function needs a docstring\n")
    r = lumina("review", "calc.py", "--no-save", cwd=repo, extra_env=env)
    assert r.returncode == 1                                                 # fail_on from .lumina.yml
    assert "Every function needs a docstring" in fake_review["review"][-1]["system"]

    (repo / ".lumina.yml").write_text("fail_on: sometimes\n")
    r = lumina("review", "calc.py", cwd=repo, extra_env=env)
    assert r.returncode == 2 and "fail_on must be one of" in r.stderr


def test_bad_token_and_unreachable_server(lumina, repo):
    r = lumina("review", "calc.py", cwd=repo, extra_env={"LUMINA_TOKEN": "lum_" + "x" * 43,
                                                        "LUMINA_SERVER": "http://127.0.0.1:9"})
    assert r.returncode == 2 and "Can't reach the Lumina server" in r.stderr
