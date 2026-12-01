"""GitHub App: webhook signatures, linking installations safely, the review queue, and posting reviews."""

import hashlib
import hmac
import json

import pytest
from sqlalchemy import insert, select

from app import config
from app.core.db import transaction
from app.core.schema import github_installations, memberships, pr_reviews
from app.github import diff, reviewer
from app.github import client as gh
from tests.conftest import User

SECRET = "test-webhook-secret"


@pytest.fixture(autouse=True)
def github_config(monkeypatch):
    monkeypatch.setattr(config, "GITHUB_WEBHOOK_SECRET", SECRET)
    monkeypatch.setattr(config, "GITHUB_APP_ID", "12345")
    monkeypatch.setattr(config, "GITHUB_APP_SLUG", "prodsuite-test")
    monkeypatch.setattr(config, "GITHUB_APP_PRIVATE_KEY", "unused-in-tests")
    monkeypatch.setattr(config, "GITHUB_CLIENT_ID", "Iv1.test")
    monkeypatch.setattr(config, "GITHUB_CLIENT_SECRET", "test-client-secret")
    monkeypatch.setattr(config, "GITHUB_MAX_REVIEWS_PER_HOUR", 30)


@pytest.fixture
def submitted(monkeypatch):
    """Record queued reviews instead of running them."""
    ids = []
    monkeypatch.setattr(reviewer, "submit", ids.append)
    return ids


def send(client, event, payload, secret=SECRET):
    body = json.dumps(payload).encode()
    sig = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return client.post("/api/py/github/webhook", content=body,
                       headers={"X-GitHub-Event": event, "X-Hub-Signature-256": sig, "Content-Type": "application/json"})


def pr_event(action="opened", sha="a" * 40, number=7, installation=111, draft=False,
             head_repo="acme/api", author="MEMBER"):
    return {
        "action": action, "installation": {"id": installation}, "repository": {"full_name": "acme/api"},
        "pull_request": {
            "number": number, "title": "Add login", "html_url": f"https://github.com/acme/api/pull/{number}",
            "draft": draft, "author_association": author,
            "head": {"sha": sha, "repo": {"full_name": head_repo}}, "base": {"repo": {"full_name": "acme/api"}},
        },
    }


def link_installation(user: User, installation_id=111, account="acme"):
    ws = user.me()["workspace_id"]
    with transaction() as conn:
        conn.execute(insert(github_installations).values(
            id=installation_id, workspace_id=ws, account_login=account, account_type="Organization", linked_by=user.id))
    return ws


def reviews_for(pr_number=7):
    with transaction() as conn:
        return conn.execute(select(pr_reviews).where(pr_reviews.c.pr_number == pr_number)
                            .order_by(pr_reviews.c.created_at)).mappings().all()


# ---------------------------------------------------------------------------
# Webhook signature
# ---------------------------------------------------------------------------

def test_webhook_rejects_bad_or_missing_signature(client):
    assert send(client, "ping", {}, secret="wrong").status_code == 401
    res = client.post("/api/py/github/webhook", content=b"{}", headers={"X-GitHub-Event": "ping"})
    assert res.status_code == 401


def test_webhook_needs_configuration(client, monkeypatch):
    monkeypatch.setattr(config, "GITHUB_WEBHOOK_SECRET", "")
    assert send(client, "ping", {}).status_code == 503


def test_webhook_ping(client):
    assert send(client, "ping", {"zen": "hi"}).status_code == 200


# ---------------------------------------------------------------------------
# Pull request events
# ---------------------------------------------------------------------------

def test_pr_for_unlinked_installation_is_ignored(client, submitted):
    res = send(client, "pull_request", pr_event())
    assert res.status_code == 202 and "not linked" in res.json()["ignored"]
    assert submitted == [] and reviews_for() == []


def test_pr_opened_queues_one_review_per_commit(client, alice, submitted):
    ws = link_installation(alice)
    res = send(client, "pull_request", pr_event())
    assert res.json()["status"] == "queued"
    rows = reviews_for()
    assert len(rows) == 1 and str(rows[0]["workspace_id"]) == ws and rows[0]["status"] == "queued"
    assert submitted == [str(rows[0]["id"])]

    # GitHub redelivers the same event: no second review
    assert "already has a review" in send(client, "pull_request", pr_event()).json()["ignored"]
    assert len(reviews_for()) == 1 and len(submitted) == 1


def test_new_push_supersedes_older_review(client, alice, submitted):
    link_installation(alice)
    send(client, "pull_request", pr_event(sha="a" * 40))
    send(client, "pull_request", pr_event(action="synchronize", sha="b" * 40))
    statuses = {r["head_sha"][0]: r["status"] for r in reviews_for()}
    assert statuses == {"a": "superseded", "b": "queued"}


def test_closing_the_pr_cancels_pending_reviews(client, alice, submitted):
    link_installation(alice)
    send(client, "pull_request", pr_event())
    assert send(client, "pull_request", pr_event(action="closed")).json()["cancelled"] == 1
    assert reviews_for()[0]["status"] == "cancelled"


@pytest.mark.parametrize("kwargs,reason", [
    ({"draft": True}, "Draft"),
    ({"head_repo": "stranger/api", "author": "CONTRIBUTOR"}, "forks"),
])
def test_drafts_and_outsider_forks_are_skipped(client, alice, submitted, kwargs, reason):
    link_installation(alice)
    send(client, "pull_request", pr_event(**kwargs))
    row = reviews_for()[0]
    assert row["status"] == "skipped" and reason in row["error"] and submitted == []


def test_fork_from_a_collaborator_is_reviewed(client, alice, submitted):
    link_installation(alice)
    send(client, "pull_request", pr_event(head_repo="dev/api-fork", author="COLLABORATOR"))
    assert reviews_for()[0]["status"] == "queued"


def test_hourly_limit(client, alice, submitted, monkeypatch):
    monkeypatch.setattr(config, "GITHUB_MAX_REVIEWS_PER_HOUR", 1)
    link_installation(alice)
    send(client, "pull_request", pr_event(number=1))
    send(client, "pull_request", pr_event(number=2))
    assert reviews_for(2)[0]["status"] == "skipped" and "Hourly limit" in reviews_for(2)[0]["error"]


def test_uninstalling_on_github_removes_the_link(client, alice):
    link_installation(alice)
    send(client, "installation", {"action": "deleted", "installation": {"id": 111}})
    with transaction() as conn:
        assert conn.execute(select(github_installations)).first() is None


# ---------------------------------------------------------------------------
# Linking installations
# ---------------------------------------------------------------------------

@pytest.fixture
def github_user(monkeypatch):
    """Fake GitHub OAuth: the code belongs to a GitHub user with these installations."""
    installs = [{"id": 111, "account": {"login": "acme", "type": "Organization"}}]
    monkeypatch.setattr(gh, "exchange_oauth_code", lambda code: f"token-for-{code}")
    monkeypatch.setattr(gh, "user_installations", lambda token: installs)
    return installs


def test_link_needs_connect_first(alice, github_user):
    res = alice.post("/api/py/github/link", json={"code": "abc"})
    assert res.status_code == 400 and "expired" in res.json()["detail"]


def test_link_only_installations_github_confirms(alice, github_user):
    started = alice.post("/api/py/github/connect").json()
    assert started["install_url"] == "https://github.com/apps/prodsuite-test/installations/new"
    res = alice.post("/api/py/github/link", json={"code": "abc"}).json()
    assert res == {"linked": ["acme"], "already_linked_elsewhere": [], "found": 1}
    status = alice.get("/api/py/github/status").json()
    assert [i["account"] for i in status["installations"]] == ["acme"] and status["configured"] is True
    # The connect window is single-use
    assert alice.post("/api/py/github/link", json={"code": "abc"}).status_code == 400


def test_link_state_must_match(alice, github_user):
    alice.post("/api/py/github/connect")
    res = alice.post("/api/py/github/link", json={"code": "abc", "state": "forged"})
    assert res.status_code == 400


def test_installation_is_never_moved_between_workspaces(alice, bob, github_user):
    link_installation(alice)
    bob.post("/api/py/github/connect")
    res = bob.post("/api/py/github/link", json={"code": "xyz"}).json()
    assert res["linked"] == [] and res["already_linked_elsewhere"] == ["acme"]
    assert bob.get("/api/py/github/status").json()["installations"] == []


def test_github_data_is_private_to_the_workspace(client, alice, bob, submitted):
    link_installation(alice)
    send(client, "pull_request", pr_event())
    assert len(alice.get("/api/py/github/reviews").json()) == 1
    assert bob.get("/api/py/github/reviews").json() == []
    assert bob.delete("/api/py/github/installations/111").status_code == 404


def test_only_owners_unlink(client, alice, bob):
    ws = link_installation(alice)
    bob.me()
    with transaction() as conn:
        conn.execute(insert(memberships).values(workspace_id=ws, user_id=bob.id, role="editor"))
    assert bob.delete("/api/py/github/installations/111", workspace=ws).status_code == 403
    assert alice.delete("/api/py/github/installations/111").status_code == 200


# ---------------------------------------------------------------------------
# Mapping findings to diff lines
# ---------------------------------------------------------------------------

PATCH = """@@ -1,4 +1,6 @@
 import os
-def get_user(db, uid):
+def get_user(db, uid):
+    q = f"SELECT * FROM users WHERE id = {uid}"
+    return db.execute(q)

 def other():
\\ No newline at end of file"""


def test_parse_patch_uses_new_side_line_numbers():
    lines = diff.parse_patch(PATCH)
    assert lines[1] == "import os" and lines[2] == "def get_user(db, uid):"
    assert lines[3].strip().startswith("q = f") and lines[4].strip() == "return db.execute(q)"
    assert lines[6] == "def other():"


def test_locate_by_quoted_code_and_by_line():
    files = diff.build_review_input([{"filename": "app/users.py", "status": "modified", "patch": PATCH}]).files
    a = diff.locate("users.py:L99", 'q = f"SELECT * FROM users WHERE id = {uid}"\nreturn db.execute(q)', files)
    assert (a.path, a.start, a.end, a.exact) == ("app/users.py", 3, 4, True)
    b = diff.locate("app/users.py:L4", None, files)
    assert (b.start, b.exact) == (4, False)
    assert diff.locate("app/users.py:L40", None, files) is None      # not in the diff
    assert diff.locate("unknown.py:L3", None, files) is None


def test_build_review_input_skips_and_limits():
    files = [
        {"filename": "a.py", "status": "modified", "patch": PATCH},
        {"filename": "gone.py", "status": "removed", "patch": PATCH},
        {"filename": "logo.png", "status": "added"},                       # binary: no patch
        {"filename": "bundle.min.js", "status": "modified", "patch": PATCH},
    ]
    ri = diff.build_review_input(files)
    assert list(ri.files) == ["a.py"] and ri.text.startswith("diff --git a/a.py b/a.py")
    assert ri.skipped == {"removed": 1, "binary_or_too_large": 1, "generated": 1, "over_total_limit": 0}


# ---------------------------------------------------------------------------
# Running a review end to end (fake GitHub API, fake model)
# ---------------------------------------------------------------------------

class FakeGitHub:
    def __init__(self, sha, reject_comments=False):
        self.sha, self.reject_comments, self.posted = sha, reject_comments, []

    def __call__(self, installation_id):
        return self

    def get_pull(self, repo, number):
        return {"state": "open", "head": {"sha": self.sha}}

    def list_pull_files(self, repo, number):
        return [{"filename": "app/users.py", "status": "modified", "patch": PATCH}]

    def create_review(self, repo, number, commit_id, body, comments):
        if comments and self.reject_comments:
            raise gh.GitHubError("Unprocessable", 422)
        self.posted.append({"body": body, "comments": comments, "commit_id": commit_id})
        return {"html_url": f"https://github.com/{repo}/pull/{number}#review-1"}


def fake_review_result():
    return {
        "status": "complete",
        "data": {
            "health_score": 70, "explanation": "SQL built from user input.",
            "findings": [
                {"id": "f1", "agent": "security", "severity": "critical", "line_ref": "users.py:L3",
                 "description": "SQL injection | via f-string", "category": "security"},
                {"id": "f2", "agent": "quality", "severity": "low", "line_ref": "users.py:L1",
                 "description": "Unused import", "category": "quality"},
            ],
            "fixes": [{"finding_id": "f1", "original_code": 'q = f"SELECT * FROM users WHERE id = {uid}"',
                       "suggested_code": 'q = "SELECT * FROM users WHERE id = %s"'}],
        },
    }


def queued_review(client, alice, sha="c" * 40):
    link_installation(alice)
    return str(reviews_for()[0]["id"]) if send(client, "pull_request", pr_event(sha=sha)) else None


def test_review_posts_summary_and_inline_suggestion(client, alice, submitted, monkeypatch):
    review_id = queued_review(client, alice)
    fake = FakeGitHub("c" * 40)
    monkeypatch.setattr(reviewer, "InstallationClient", fake)
    monkeypatch.setattr(reviewer, "stream_review", lambda *a, **k: iter([fake_review_result()]))

    reviewer.run_review(review_id)

    [post] = fake.posted
    assert post["commit_id"] == "c" * 40
    assert "Health score: 70/100" in post["body"] and "SQL injection \\| via f-string" in post["body"]
    assert "Unused import" in post["body"]                       # low severity: summary only
    [comment] = post["comments"]
    assert comment["path"] == "app/users.py" and comment["line"] == 3 and comment["side"] == "RIGHT"
    assert "```suggestion\nq = \"SELECT * FROM users WHERE id = %s\"\n```" in comment["body"]

    row = reviews_for()[0]
    assert row["status"] == "completed" and row["health_score"] == 70 and row["inline_comments"] == 1
    assert row["github_review_url"].endswith("#review-1")


def test_rejected_inline_comments_fall_back_to_summary(client, alice, submitted, monkeypatch):
    review_id = queued_review(client, alice)
    fake = FakeGitHub("c" * 40, reject_comments=True)
    monkeypatch.setattr(reviewer, "InstallationClient", fake)
    monkeypatch.setattr(reviewer, "stream_review", lambda *a, **k: iter([fake_review_result()]))
    reviewer.run_review(review_id)
    assert fake.posted[0]["comments"] == [] and reviews_for()[0]["inline_comments"] == 0


def test_outdated_commit_is_not_reviewed(client, alice, submitted, monkeypatch):
    review_id = queued_review(client, alice)
    fake = FakeGitHub("d" * 40)        # the PR has moved on to another commit
    monkeypatch.setattr(reviewer, "InstallationClient", fake)
    monkeypatch.setattr(reviewer, "stream_review", lambda *a, **k: pytest.fail("model should not be called"))
    reviewer.run_review(review_id)
    assert fake.posted == [] and reviews_for()[0]["status"] == "superseded"


def test_model_failure_marks_review_failed(client, alice, submitted, monkeypatch):
    review_id = queued_review(client, alice)
    fake = FakeGitHub("c" * 40)
    monkeypatch.setattr(reviewer, "InstallationClient", fake)
    monkeypatch.setattr(reviewer, "stream_review",
                        lambda *a, **k: iter([{"status": "error", "message": "Review failed: rate limited."}]))
    reviewer._run_safely(review_id)
    row = reviews_for()[0]
    assert row["status"] == "failed" and "rate limited" in row["error"] and fake.posted == []


def test_restart_recovery(client, alice, submitted):
    queued_review(client, alice)
    with transaction() as conn:
        conn.execute(pr_reviews.update().values(status="running"))
    reviewer.recover()
    row = reviews_for()[0]
    assert row["status"] == "failed" and "restarted" in row["error"]


def test_app_jwt_is_signed_with_the_private_key(monkeypatch):
    import jwt as pyjwt
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption()).decode()
    monkeypatch.setattr(config, "GITHUB_APP_PRIVATE_KEY", pem)
    claims = pyjwt.decode(gh._app_jwt(), key.public_key(), algorithms=["RS256"])
    assert claims["iss"] == "12345" and 0 < claims["exp"] - claims["iat"] <= 600
