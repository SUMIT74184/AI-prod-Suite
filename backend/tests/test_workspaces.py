"""Team workspaces: creating, inviting by verified email, roles, removing and leaving."""

from sqlalchemy import select, update

from app.core.db import transaction
from app.core.schema import audit_events, users, workspace_invites
from tests.conftest import User


def set_email(user: User, email: str, verified: bool = True) -> None:
    user.me()
    with transaction() as conn:
        conn.execute(update(users).where(users.c.id == user.id).values(email=email, email_verified=verified))


def make_team(owner: User, name="Acme") -> str:
    res = owner.post("/api/py/workspaces", json={"name": name})
    assert res.status_code == 200, res.text
    assert res.json()["kind"] == "team" and res.json()["role"] == "owner"
    return res.json()["id"]


def join(owner: User, ws: str, user: User, email: str, role="editor") -> None:
    set_email(user, email)
    assert owner.post("/api/py/workspaces/current/invites", workspace=ws,
                      json={"email": email, "role": role}).status_code == 200
    invite = user.get("/api/py/workspaces/invites").json()[0]
    assert user.post(f"/api/py/workspaces/invites/{invite['id']}/accept").status_code == 200


# ---------------------------------------------------------------------------
# Creating and listing
# ---------------------------------------------------------------------------

def test_create_and_list_workspaces(alice):
    personal = alice.me()["workspace_id"]
    team = make_team(alice, "Zeta team")
    listed = alice.get("/api/py/workspaces").json()
    assert [w["id"] for w in listed] == [personal, team]        # personal first
    assert listed[1] == {**listed[1], "name": "Zeta team", "kind": "team", "role": "owner", "members": 1}
    assert alice.get("/api/py/me", workspace=team).json()["role"] == "owner"
    assert alice.get("/api/py/workspaces/current", workspace=team).json()["name"] == "Zeta team"


def test_workspace_name_is_required(alice):
    assert alice.post("/api/py/workspaces", json={"name": "   "}).status_code == 400
    assert alice.post("/api/py/workspaces", json={"name": ""}).status_code == 422


def test_rename_needs_owner(alice, bob):
    ws = make_team(alice)
    join(alice, ws, bob, "bob@example.com", "editor")
    assert bob.patch("/api/py/workspaces/current", workspace=ws, json={"name": "Mine"}).status_code == 403
    assert alice.patch("/api/py/workspaces/current", workspace=ws, json={"name": "Acme Inc"}).json()["name"] == "Acme Inc"


# ---------------------------------------------------------------------------
# Invites
# ---------------------------------------------------------------------------

def test_invite_accept_flow(alice, bob):
    ws = make_team(alice)
    set_email(bob, "bob@example.com")
    res = alice.post("/api/py/workspaces/current/invites", workspace=ws, json={"email": " Bob@Example.com ", "role": "reviewer"})
    assert res.status_code == 200 and res.json()["email"] == "bob@example.com"

    # Bob can't use the workspace until he accepts
    assert bob.get("/api/py/me", workspace=ws).status_code == 404
    invites = bob.get("/api/py/workspaces/invites").json()
    assert [(i["workspace_name"], i["role"]) for i in invites] == [("Acme", "reviewer")]

    joined = bob.post(f"/api/py/workspaces/invites/{invites[0]['id']}/accept").json()
    assert joined["id"] == ws and joined["role"] == "reviewer" and joined["members"] == 2
    assert bob.get("/api/py/me", workspace=ws).json()["role"] == "reviewer"
    assert bob.get("/api/py/workspaces/invites").json() == []

    members = alice.get("/api/py/workspaces/current/members", workspace=ws).json()
    assert {m["user_id"]: m["role"] for m in members["members"]} == {alice.id: "owner", bob.id: "reviewer"}
    assert members["invites"] == []
    with transaction() as conn:
        actions = set(conn.execute(select(audit_events.c.action).where(audit_events.c.workspace_id == ws)).scalars())
    assert {"workspace.create", "workspace.invite", "workspace.join"} <= actions


def test_invite_needs_verified_matching_email(alice, bob, client):
    ws = make_team(alice)
    alice.post("/api/py/workspaces/current/invites", workspace=ws, json={"email": "bob@example.com"})
    invite_id = alice.get("/api/py/workspaces/current/members", workspace=ws).json()["invites"][0]["id"]

    # Unverified address: no invite visible, can't accept
    set_email(bob, "bob@example.com", verified=False)
    assert bob.get("/api/py/workspaces/invites").json() == []
    assert bob.post(f"/api/py/workspaces/invites/{invite_id}/accept").status_code == 404

    # Someone else entirely
    mallory = User(client)
    set_email(mallory, "mallory@example.com")
    assert mallory.post(f"/api/py/workspaces/invites/{invite_id}/accept").status_code == 404
    assert mallory.delete(f"/api/py/workspaces/invites/{invite_id}").status_code == 404
    assert mallory.get("/api/py/me", workspace=ws).status_code == 404

    set_email(bob, "bob@example.com", verified=True)
    assert bob.post(f"/api/py/workspaces/invites/{invite_id}/accept").status_code == 200


def test_expired_invite_cannot_be_accepted(alice, bob):
    ws = make_team(alice)
    set_email(bob, "bob@example.com")
    alice.post("/api/py/workspaces/current/invites", workspace=ws, json={"email": "bob@example.com"})
    with transaction() as conn:
        conn.execute(update(workspace_invites).values(created_at=workspace_invites.c.created_at - __import__("datetime").timedelta(days=15)))
        invite_id = str(conn.execute(select(workspace_invites.c.id)).scalar_one())
    assert bob.get("/api/py/workspaces/invites").json() == []
    assert bob.post(f"/api/py/workspaces/invites/{invite_id}/accept").status_code == 404
    # Inviting again restarts the clock
    alice.post("/api/py/workspaces/current/invites", workspace=ws, json={"email": "bob@example.com"})
    assert len(bob.get("/api/py/workspaces/invites").json()) == 1


def test_decline_and_revoke(alice, bob):
    ws = make_team(alice)
    set_email(bob, "bob@example.com")
    alice.post("/api/py/workspaces/current/invites", workspace=ws, json={"email": "bob@example.com"})
    invite_id = bob.get("/api/py/workspaces/invites").json()[0]["id"]
    assert bob.delete(f"/api/py/workspaces/invites/{invite_id}").status_code == 200
    assert alice.get("/api/py/workspaces/current/members", workspace=ws).json()["invites"] == []

    inv = alice.post("/api/py/workspaces/current/invites", workspace=ws, json={"email": "bob@example.com"}).json()
    assert alice.delete(f"/api/py/workspaces/current/invites/{inv['id']}", workspace=ws).status_code == 200
    assert bob.get("/api/py/workspaces/invites").json() == []
    assert alice.delete("/api/py/workspaces/current/invites/not-a-uuid", workspace=ws).status_code == 404


def test_only_owners_invite_and_only_into_team_workspaces(alice, bob):
    assert alice.post("/api/py/workspaces/current/invites", json={"email": "x@example.com"}).status_code == 400
    ws = make_team(alice)
    join(alice, ws, bob, "bob@example.com", "editor")
    assert bob.post("/api/py/workspaces/current/invites", workspace=ws, json={"email": "x@example.com"}).status_code == 403
    assert bob.get("/api/py/workspaces/current/members", workspace=ws).json()["invites"] == []   # editors don't see invites
    assert alice.post("/api/py/workspaces/current/invites", workspace=ws, json={"email": "nope"}).status_code == 400
    assert alice.post("/api/py/workspaces/current/invites", workspace=ws,
                      json={"email": "bob@example.com"}).status_code == 409          # already a member
    assert alice.post("/api/py/workspaces/current/invites", workspace=ws,
                      json={"email": "x@example.com", "role": "admin"}).status_code == 422


def test_owner_of_another_workspace_cannot_touch_this_one(alice, bob):
    ws = make_team(alice)
    make_team(bob, "Bob's team")
    # Bob owns a workspace, but naming Alice's in the header doesn't get him in
    assert bob.post("/api/py/workspaces/current/invites", workspace=ws, json={"email": "b@example.com"}).status_code == 404
    assert bob.delete(f"/api/py/workspaces/current/members/{alice.id}", workspace=ws).status_code == 404


# ---------------------------------------------------------------------------
# Roles, removing, leaving
# ---------------------------------------------------------------------------

def test_change_role(alice, bob):
    ws = make_team(alice)
    join(alice, ws, bob, "bob@example.com", "viewer")
    assert bob.post("/api/py/prompt-playground/prompts", workspace=ws, json={"name": "p", "user_prompt": "x"}).status_code == 403
    assert bob.patch(f"/api/py/workspaces/current/members/{bob.id}", workspace=ws, json={"role": "owner"}).status_code == 403

    assert alice.patch(f"/api/py/workspaces/current/members/{bob.id}", workspace=ws, json={"role": "editor"}).status_code == 200
    assert bob.post("/api/py/prompt-playground/prompts", workspace=ws, json={"name": "p", "user_prompt": "x"}).status_code == 200
    assert alice.patch("/api/py/workspaces/current/members/user_nobody123456", workspace=ws,
                       json={"role": "editor"}).status_code == 404


def test_workspace_keeps_an_owner(alice, bob):
    ws = make_team(alice)
    join(alice, ws, bob, "bob@example.com", "editor")
    assert alice.patch(f"/api/py/workspaces/current/members/{alice.id}", workspace=ws, json={"role": "editor"}).status_code == 400
    assert alice.delete(f"/api/py/workspaces/current/members/{alice.id}", workspace=ws).status_code == 400

    # With a second owner, the first can step down
    alice.patch(f"/api/py/workspaces/current/members/{bob.id}", workspace=ws, json={"role": "owner"})
    assert alice.patch(f"/api/py/workspaces/current/members/{alice.id}", workspace=ws, json={"role": "editor"}).status_code == 200
    assert alice.get("/api/py/me", workspace=ws).json()["role"] == "editor"


def test_remove_and_leave(alice, bob, client):
    ws = make_team(alice)
    join(alice, ws, bob, "bob@example.com", "editor")
    carol = User(client)
    join(alice, ws, carol, "carol@example.com", "viewer")

    # Editors can't remove others, but anyone can leave
    assert bob.delete(f"/api/py/workspaces/current/members/{carol.id}", workspace=ws).status_code == 403
    assert carol.delete(f"/api/py/workspaces/current/members/{carol.id}", workspace=ws).json()["status"] == "left"
    assert carol.get("/api/py/me", workspace=ws).status_code == 404

    assert alice.delete(f"/api/py/workspaces/current/members/{bob.id}", workspace=ws).json()["status"] == "removed"
    assert bob.get("/api/py/me", workspace=ws).status_code == 404
    assert [w["kind"] for w in bob.get("/api/py/workspaces").json()] == ["personal"]


def test_personal_workspace_cannot_be_left(alice):
    assert alice.delete(f"/api/py/workspaces/current/members/{alice.id}").status_code == 400


def test_team_data_is_shared_and_personal_data_is_not(alice, bob):
    ws = make_team(alice)
    join(alice, ws, bob, "bob@example.com", "editor")
    alice.post("/api/py/prompt-playground/prompts", workspace=ws, json={"name": "Team prompt", "user_prompt": "x"})
    alice.post("/api/py/prompt-playground/prompts", json={"name": "Alice only", "user_prompt": "x"})
    team_names = {p["name"] for p in bob.get("/api/py/prompt-playground/prompts", workspace=ws).json()}
    assert "Team prompt" in team_names and "Alice only" not in team_names


def test_review_stream_without_header_saves_in_the_jobs_workspace(alice, monkeypatch):
    """EventSource can't send X-Workspace-Id; the stream must still save to the team workspace."""
    from app.routers import code_review
    done = {"status": "complete", "message": "", "data": {"findings": [], "health_score": 100}}
    monkeypatch.setattr(code_review, "stream_review", lambda *a, **k: iter([done]))
    ws = make_team(alice)
    job = alice.post("/api/py/code-review/jobs", workspace=ws, json={"code": "x = 1", "session_id": "conv-team-1"}).json()
    res = alice.get(f"/api/py/code-review/jobs/{job['job_id']}/stream")      # no header, like EventSource
    assert '"status": "complete"' in res.text
    assert [c["id"] for c in alice.get("/api/py/conversations", workspace=ws).json()] == ["conv-team-1"]
    assert alice.get("/api/py/conversations").json() == []
    assert len(alice.get("/api/py/conversations/conv-team-1", workspace=ws).json()["messages"]) == 2
