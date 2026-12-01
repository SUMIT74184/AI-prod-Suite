"""
routers/workspaces.py
=====================
Team workspaces: create one, invite people by email, change roles, remove members.

    GET    /api/py/workspaces                          workspaces I belong to (with my role)
    POST   /api/py/workspaces                          create a team workspace; I become its owner
    GET    /api/py/workspaces/current                  the workspace named by X-Workspace-Id
    PATCH  /api/py/workspaces/current                  rename it (owner)
    GET    /api/py/workspaces/current/members          members, plus pending invites for owners
    POST   /api/py/workspaces/current/invites          invite an email address (owner, team workspaces only)
    DELETE /api/py/workspaces/current/invites/{id}     revoke an invite (owner)
    PATCH  /api/py/workspaces/current/members/{user}   change a member's role (owner)
    DELETE /api/py/workspaces/current/members/{user}   remove a member (owner), or leave (yourself)
    GET    /api/py/workspaces/invites                  invites addressed to my verified email
    POST   /api/py/workspaces/invites/{id}/accept      join the workspace
    DELETE /api/py/workspaces/invites/{id}             decline

Like every other route, "current" is whatever X-Workspace-Id resolves to in
core/auth.py, so the caller's role there is already checked.

An invite is matched to a person by their *verified* email address from
Clerk, so signing up with someone else's unverified address doesn't let you
take their invite. No email is sent: the invitee sees the invite in the
workspace switcher the next time they sign in.

A workspace always keeps at least one owner. Personal workspaces stay
single-person; invites and role changes need a team workspace.
"""

import logging
import re
import uuid
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import and_, delete, func, insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import Connection

from app.core.auth import AuthContext, audit, current_ctx, require_role
from app.core.db import transaction
from app.core.schema import memberships, users, workspace_invites, workspaces

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/py/workspaces", tags=["Workspaces"])

Role = Literal["owner", "editor", "reviewer", "viewer"]
INVITE_TTL_DAYS = 14
MAX_TEAM_WORKSPACES_PER_USER = 20
MAX_MEMBERS = 100                   # members + open invites per workspace
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _invite_fresh():
    return workspace_invites.c.created_at > func.now() - func.make_interval(0, 0, 0, INVITE_TTL_DAYS)


def _valid_uuid(value: str, what: str) -> str:
    try:
        return str(uuid.UUID(value))
    except ValueError:
        raise HTTPException(status_code=404, detail=f"{what} not found.")


def _workspace(conn: Connection, workspace_id: str):
    return conn.execute(select(workspaces).where(workspaces.c.id == workspace_id)).mappings().one()


def _require_team(ws) -> None:
    if ws["kind"] != "team":
        raise HTTPException(status_code=400,
                            detail="Personal workspaces can't be shared. Create a team workspace to invite people.")


def _lock_members(conn: Connection, workspace_id: str) -> dict:
    """{user_id: role} for the workspace, locked until the transaction ends so two
    owners demoting each other at once can't leave the workspace without one."""
    rows = conn.execute(select(memberships.c.user_id, memberships.c.role)
                        .where(memberships.c.workspace_id == workspace_id)
                        .with_for_update()).all()
    return {r.user_id: r.role for r in rows}


# ---------------------------------------------------------------------------
# My workspaces
# ---------------------------------------------------------------------------

class CreateWorkspaceRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)


class RenameWorkspaceRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)


def _summary(row, role: str, members: int) -> dict:
    return {"id": str(row["id"]), "name": row["name"], "kind": row["kind"], "role": role, "members": members,
            "created_at": row["created_at"].isoformat()}


@router.get("")
def list_workspaces(ctx: AuthContext = Depends(current_ctx)) -> List[dict]:
    """Every workspace the caller belongs to, personal first, then by name."""
    counts = (select(memberships.c.workspace_id, func.count().label("n"))
              .group_by(memberships.c.workspace_id).subquery())
    q = (select(workspaces, memberships.c.role, counts.c.n)
         .join(memberships, and_(memberships.c.workspace_id == workspaces.c.id, memberships.c.user_id == ctx.user_id))
         .join(counts, counts.c.workspace_id == workspaces.c.id)
         .order_by((workspaces.c.kind != "personal"), func.lower(workspaces.c.name)))
    with transaction() as conn:
        rows = conn.execute(q).mappings().all()
    return [_summary(r, r["role"], r["n"]) for r in rows]


@router.post("")
def create_workspace(req: CreateWorkspaceRequest, ctx: AuthContext = Depends(current_ctx)) -> dict:
    name = req.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Give the workspace a name.")
    with transaction() as conn:
        owned = conn.execute(select(func.count()).select_from(workspaces)
                             .where(workspaces.c.created_by == ctx.user_id, workspaces.c.kind == "team")).scalar_one()
        if owned >= MAX_TEAM_WORKSPACES_PER_USER:
            raise HTTPException(status_code=400,
                                detail=f"You can create up to {MAX_TEAM_WORKSPACES_PER_USER} team workspaces.")
        row = conn.execute(insert(workspaces).values(name=name, kind="team", created_by=ctx.user_id)
                           .returning(workspaces)).mappings().one()
        conn.execute(insert(memberships).values(workspace_id=row["id"], user_id=ctx.user_id, role="owner"))
        audit(AuthContext(user_id=ctx.user_id, workspace_id=str(row["id"]), role="owner", is_admin=ctx.is_admin),
              "workspace.create", "workspace", row["id"], {"name": name}, conn=conn)
    return _summary(row, "owner", 1)


@router.get("/current")
def current_workspace(ctx: AuthContext = Depends(require_role("viewer"))) -> dict:
    with transaction() as conn:
        row = _workspace(conn, ctx.workspace_id)
        n = conn.execute(select(func.count()).select_from(memberships)
                         .where(memberships.c.workspace_id == ctx.workspace_id)).scalar_one()
    return _summary(row, ctx.role, n)


@router.patch("/current")
def rename_workspace(req: RenameWorkspaceRequest, ctx: AuthContext = Depends(require_role("owner"))) -> dict:
    name = req.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Give the workspace a name.")
    with transaction() as conn:
        conn.execute(update(workspaces).where(workspaces.c.id == ctx.workspace_id).values(name=name))
        audit(ctx, "workspace.rename", "workspace", ctx.workspace_id, {"name": name}, conn=conn)
    return current_workspace(ctx)


# ---------------------------------------------------------------------------
# Members and invites (current workspace)
# ---------------------------------------------------------------------------

class InviteRequest(BaseModel):
    email: str = Field(max_length=254)
    role: Role = "editor"


class RoleRequest(BaseModel):
    role: Role


@router.get("/current/members")
def list_members(ctx: AuthContext = Depends(require_role("viewer"))) -> dict:
    with transaction() as conn:
        ws = _workspace(conn, ctx.workspace_id)
        rows = conn.execute(
            select(memberships.c.user_id, memberships.c.role, memberships.c.created_at,
                   users.c.email, users.c.name)
            .join(users, users.c.id == memberships.c.user_id)
            .where(memberships.c.workspace_id == ctx.workspace_id)
            .order_by(memberships.c.created_at)).mappings().all()
        invites = []
        if ctx.has_role("owner"):
            invites = conn.execute(
                select(workspace_invites.c.id, workspace_invites.c.email, workspace_invites.c.role,
                       workspace_invites.c.created_at, users.c.name.label("invited_by"))
                .outerjoin(users, users.c.id == workspace_invites.c.invited_by)
                .where(workspace_invites.c.workspace_id == ctx.workspace_id, _invite_fresh())
                .order_by(workspace_invites.c.created_at)).mappings().all()
    return {
        "workspace": {"id": str(ws["id"]), "name": ws["name"], "kind": ws["kind"]},
        "my_role": ctx.role,
        "me": ctx.user_id,
        "members": [{"user_id": r["user_id"], "email": r["email"], "name": r["name"], "role": r["role"],
                     "joined_at": r["created_at"].isoformat()} for r in rows],
        "invites": [{"id": str(i["id"]), "email": i["email"], "role": i["role"], "invited_by": i["invited_by"],
                     "created_at": i["created_at"].isoformat()} for i in invites],
    }


@router.post("/current/invites")
def invite(req: InviteRequest, ctx: AuthContext = Depends(require_role("owner"))) -> dict:
    email = req.email.strip().lower()
    if not _EMAIL.match(email):
        raise HTTPException(status_code=400, detail="That doesn't look like an email address.")
    with transaction() as conn:
        _require_team(_workspace(conn, ctx.workspace_id))
        member = conn.execute(
            select(memberships.c.user_id).join(users, users.c.id == memberships.c.user_id)
            .where(memberships.c.workspace_id == ctx.workspace_id, func.lower(users.c.email) == email)).first()
        if member:
            raise HTTPException(status_code=409, detail=f"{email} is already a member of this workspace.")
        members = conn.execute(select(func.count()).select_from(memberships)
                               .where(memberships.c.workspace_id == ctx.workspace_id)).scalar_one()
        pending = conn.execute(select(func.count()).select_from(workspace_invites)
                               .where(workspace_invites.c.workspace_id == ctx.workspace_id,
                                      workspace_invites.c.email != email, _invite_fresh())).scalar_one()
        if members + pending >= MAX_MEMBERS:
            raise HTTPException(status_code=400, detail=f"A workspace can have up to {MAX_MEMBERS} members and invites.")
        # Inviting the same address again updates the role and restarts the expiry
        row = conn.execute(
            pg_insert(workspace_invites)
            .values(workspace_id=ctx.workspace_id, email=email, role=req.role, invited_by=ctx.user_id)
            .on_conflict_do_update(index_elements=["workspace_id", "email"],
                                   set_={"role": req.role, "invited_by": ctx.user_id, "created_at": func.now()})
            .returning(workspace_invites)).mappings().one()
        audit(ctx, "workspace.invite", "workspace_invite", row["id"], {"email": email, "role": req.role}, conn=conn)
    return {"id": str(row["id"]), "email": email, "role": req.role, "created_at": row["created_at"].isoformat()}


@router.delete("/current/invites/{invite_id}")
def revoke_invite(invite_id: str, ctx: AuthContext = Depends(require_role("owner"))) -> dict:
    invite_id = _valid_uuid(invite_id, "Invite")
    with transaction() as conn:
        row = conn.execute(delete(workspace_invites)
                           .where(workspace_invites.c.id == invite_id,
                                  workspace_invites.c.workspace_id == ctx.workspace_id)
                           .returning(workspace_invites.c.email)).first()
        if row is None:
            raise HTTPException(status_code=404, detail="Invite not found.")
        audit(ctx, "workspace.invite_revoke", "workspace_invite", invite_id, {"email": row.email}, conn=conn)
    return {"status": "revoked"}


@router.patch("/current/members/{user_id}")
def change_role(user_id: str, req: RoleRequest, ctx: AuthContext = Depends(require_role("owner"))) -> dict:
    with transaction() as conn:
        _require_team(_workspace(conn, ctx.workspace_id))
        roles = _lock_members(conn, ctx.workspace_id)
        if user_id not in roles:
            raise HTTPException(status_code=404, detail="Member not found.")
        old = roles[user_id]
        owners = [u for u, r in roles.items() if r == "owner"]
        if old == "owner" and req.role != "owner" and len(owners) == 1:
            raise HTTPException(status_code=400,
                                detail="A workspace needs at least one owner. Make someone else an owner first.")
        conn.execute(update(memberships)
                     .where(memberships.c.workspace_id == ctx.workspace_id, memberships.c.user_id == user_id)
                     .values(role=req.role))
        audit(ctx, "workspace.member_role", "user", user_id, {"from": old, "to": req.role}, conn=conn)
    return {"user_id": user_id, "role": req.role}


@router.delete("/current/members/{user_id}")
def remove_member(user_id: str, ctx: AuthContext = Depends(require_role("viewer"))) -> dict:
    leaving = user_id == ctx.user_id
    if not leaving and not ctx.has_role("owner"):
        raise HTTPException(status_code=403, detail="This needs the owner role in this workspace.")
    with transaction() as conn:
        ws = _workspace(conn, ctx.workspace_id)
        if ws["kind"] == "personal":
            raise HTTPException(status_code=400, detail="You can't leave or remove people from a personal workspace.")
        roles = _lock_members(conn, ctx.workspace_id)
        if user_id not in roles:
            raise HTTPException(status_code=404, detail="Member not found.")
        if roles[user_id] == "owner" and sum(r == "owner" for r in roles.values()) == 1:
            raise HTTPException(status_code=400,
                                detail="A workspace needs at least one owner. Make someone else an owner first.")
        conn.execute(delete(memberships)
                     .where(memberships.c.workspace_id == ctx.workspace_id, memberships.c.user_id == user_id))
        audit(ctx, "workspace.leave" if leaving else "workspace.member_remove", "user", user_id,
              {"role": roles[user_id]}, conn=conn)
    return {"status": "left" if leaving else "removed"}


# ---------------------------------------------------------------------------
# Invites addressed to me
# ---------------------------------------------------------------------------

def _my_verified_email(conn: Connection, user_id: str) -> Optional[str]:
    row = conn.execute(select(users.c.email, users.c.email_verified).where(users.c.id == user_id)).first()
    return row.email.lower() if row and row.email and row.email_verified else None


@router.get("/invites")
def my_invites(ctx: AuthContext = Depends(current_ctx)) -> List[dict]:
    with transaction() as conn:
        email = _my_verified_email(conn, ctx.user_id)
        if not email:
            return []
        mine = select(memberships.c.workspace_id).where(memberships.c.user_id == ctx.user_id)
        rows = conn.execute(
            select(workspace_invites.c.id, workspace_invites.c.role, workspace_invites.c.created_at,
                   workspaces.c.id.label("workspace_id"), workspaces.c.name.label("workspace_name"),
                   users.c.name.label("invited_by"))
            .join(workspaces, workspaces.c.id == workspace_invites.c.workspace_id)
            .outerjoin(users, users.c.id == workspace_invites.c.invited_by)
            .where(workspace_invites.c.email == email, _invite_fresh(),
                   workspace_invites.c.workspace_id.not_in(mine))
            .order_by(workspace_invites.c.created_at.desc())).mappings().all()
    return [{"id": str(r["id"]), "role": r["role"], "workspace_id": str(r["workspace_id"]),
             "workspace_name": r["workspace_name"], "invited_by": r["invited_by"],
             "created_at": r["created_at"].isoformat()} for r in rows]


def _take_my_invite(conn: Connection, invite_id: str, ctx: AuthContext):
    """Delete and return an unexpired invite addressed to the caller's verified email, or 404."""
    invite_id = _valid_uuid(invite_id, "Invite")
    email = _my_verified_email(conn, ctx.user_id)
    row = None
    if email:
        row = conn.execute(delete(workspace_invites)
                           .where(workspace_invites.c.id == invite_id, workspace_invites.c.email == email,
                                  _invite_fresh())
                           .returning(workspace_invites)).mappings().first()
    if row is None:
        # Same answer for "not yours", "expired" and "doesn't exist"
        raise HTTPException(status_code=404, detail="Invite not found or expired.")
    return row


@router.post("/invites/{invite_id}/accept")
def accept_invite(invite_id: str, ctx: AuthContext = Depends(current_ctx)) -> dict:
    with transaction() as conn:
        inv = _take_my_invite(conn, invite_id, ctx)
        conn.execute(pg_insert(memberships)
                     .values(workspace_id=inv["workspace_id"], user_id=ctx.user_id, role=inv["role"])
                     .on_conflict_do_nothing())
        role = conn.execute(select(memberships.c.role).where(memberships.c.workspace_id == inv["workspace_id"],
                                                             memberships.c.user_id == ctx.user_id)).scalar_one()
        ws = _workspace(conn, inv["workspace_id"])
        n = conn.execute(select(func.count()).select_from(memberships)
                         .where(memberships.c.workspace_id == inv["workspace_id"])).scalar_one()
        audit(AuthContext(user_id=ctx.user_id, workspace_id=str(inv["workspace_id"]), role=role,
                          is_admin=ctx.is_admin),
              "workspace.join", "workspace_invite", inv["id"], {"role": role}, conn=conn)
    return _summary(ws, role, n)


@router.delete("/invites/{invite_id}")
def decline_invite(invite_id: str, ctx: AuthContext = Depends(current_ctx)) -> dict:
    with transaction() as conn:
        inv = _take_my_invite(conn, invite_id, ctx)
        audit(AuthContext(user_id=ctx.user_id, workspace_id=str(inv["workspace_id"]), role="viewer",
                          is_admin=ctx.is_admin),
              "workspace.invite_decline", "workspace_invite", inv["id"], conn=conn)
    return {"status": "declined"}
