"""
Prompt Repository
-----------------
Prompts, their versions and run history, scoped to a workspace.

Every method takes the caller's AuthContext and only ever reads or writes
rows in ctx.workspace_id. A prompt id from another workspace behaves exactly
like a missing one.

Response shapes match the old SQLite layer so the frontend is unchanged
(settings_json, variables_schema, timestamp, ...).
"""

from typing import Any, Dict, List, Optional

import uuid

from sqlalchemy import String, and_, cast, delete, func, insert, select, update
from sqlalchemy.engine import Connection

from app.core.auth import AuthContext, audit
from app.core.db import transaction
from app.core.schema import prompt_runs, prompt_versions, prompts, workflow_versions, workflows


def _iso(value) -> Optional[str]:
    return value.isoformat() if value is not None else None


def _prompt_dict(row) -> Dict[str, Any]:
    return {
        "id": str(row["id"]), "name": row["name"], "description": row["description"] or "",
        "section": row["section"], "tags": list(row["tags"] or []), "is_favorite": bool(row["is_favorite"]),
        "created_by": row["created_by"], "status": row["status"], "latest_version": row["latest_version"],
        # The version workflows use when they follow "Live"; pinned_live says an owner chose it
        "live_version": row["live_version"] or row["latest_version"], "pinned_live": row["live_version"] is not None,
        "created_at": _iso(row["created_at"]), "updated_at": _iso(row["updated_at"]),
    }


def _version_dict(row) -> Dict[str, Any]:
    return {
        "id": str(row["id"]), "prompt_id": str(row["prompt_id"]), "version_number": row["version_number"],
        "system_prompt": row["system_prompt"] or "", "user_prompt": row["user_prompt"],
        "default_provider": row["default_provider"], "default_model": row["default_model"],
        "settings_json": row["settings"] or {}, "variables_schema": row["variables_schema"] or [],
        "created_at": _iso(row["created_at"]),
    }


def _is_uuid(value: Any) -> bool:
    try:
        uuid.UUID(str(value))
        return True
    except ValueError:
        return False


def _owned(conn: Connection, ctx: AuthContext, prompt_id: str):
    """The prompt row if it is in the caller's workspace, else None. Locks it for update."""
    if not _is_uuid(prompt_id):
        return None
    return conn.execute(
        select(prompts).where(prompts.c.id == prompt_id, prompts.c.workspace_id == ctx.workspace_id).with_for_update()
    ).mappings().first()


class PromptRepository:

    @staticmethod
    def get_all_prompts(ctx: AuthContext) -> List[Dict[str, Any]]:
        latest = (
            select(prompt_versions.c.prompt_id, prompt_versions.c.system_prompt, prompt_versions.c.user_prompt)
            .distinct(prompt_versions.c.prompt_id)
            .order_by(prompt_versions.c.prompt_id, prompt_versions.c.version_number.desc())
            .subquery()
        )
        q = (
            select(prompts, latest.c.system_prompt, latest.c.user_prompt)
            .select_from(prompts.outerjoin(latest, latest.c.prompt_id == prompts.c.id))
            .where(prompts.c.workspace_id == ctx.workspace_id)
            .order_by(prompts.c.updated_at.desc())
        )
        with transaction() as conn:
            rows = conn.execute(q).mappings().all()
        result = []
        for r in rows:
            p = _prompt_dict(r)
            p["system_prompt"] = r["system_prompt"] or ""
            p["user_prompt"] = r["user_prompt"] or ""
            result.append(p)
        return result

    @staticmethod
    def get_prompt_by_id(ctx: AuthContext, prompt_id: str) -> Optional[Dict[str, Any]]:
        with transaction() as conn:
            row = _owned(conn, ctx, prompt_id)
            if row is None:
                return None
            versions = conn.execute(
                select(prompt_versions).where(prompt_versions.c.prompt_id == prompt_id)
                .order_by(prompt_versions.c.version_number)
            ).mappings().all()
        p = _prompt_dict(row)
        p["versions"] = [_version_dict(v) for v in versions]
        latest = p["versions"][-1] if p["versions"] else None
        p["system_prompt"] = latest["system_prompt"] if latest else ""
        p["user_prompt"] = latest["user_prompt"] if latest else ""
        return p

    @staticmethod
    def create_prompt(ctx: AuthContext, name: str, description: str, section: str, tags: List[str],
                      system_prompt: str, user_prompt: str, provider: str = "OpenRouter",
                      model: str = "") -> Dict[str, Any]:
        with transaction() as conn:
            prompt_id = conn.execute(
                insert(prompts).values(
                    workspace_id=ctx.workspace_id, name=name, description=description, section=section,
                    tags=tags, created_by=ctx.user_id, status="Published", latest_version=1,
                ).returning(prompts.c.id)
            ).scalar_one()
            conn.execute(insert(prompt_versions).values(
                prompt_id=prompt_id, version_number=1, system_prompt=system_prompt, user_prompt=user_prompt,
                default_provider=provider, default_model=model, created_by=ctx.user_id,
            ))
            audit(ctx, "prompt.create", "prompt", prompt_id, {"name": name}, conn=conn)
        return PromptRepository.get_prompt_by_id(ctx, str(prompt_id))  # type: ignore[return-value]

    @staticmethod
    def add_version(ctx: AuthContext, prompt_id: str, system_prompt: str, user_prompt: str,
                    provider: str = "OpenRouter", model: str = "") -> Optional[Dict[str, Any]]:
        with transaction() as conn:
            row = _owned(conn, ctx, prompt_id)   # row lock: two saves can't take the same number
            if row is None:
                raise ValueError("Prompt not found")
            number = row["latest_version"] + 1
            conn.execute(insert(prompt_versions).values(
                prompt_id=prompt_id, version_number=number, system_prompt=system_prompt,
                user_prompt=user_prompt, default_provider=provider, default_model=model, created_by=ctx.user_id,
            ))
            conn.execute(update(prompts).where(prompts.c.id == prompt_id)
                         .values(latest_version=number, updated_at=func.now()))
            audit(ctx, "prompt.version", "prompt", prompt_id, {"version": number}, conn=conn)
        return PromptRepository.get_prompt_by_id(ctx, prompt_id)

    @staticmethod
    def delete_prompt(ctx: AuthContext, prompt_id: str) -> bool:
        with transaction() as conn:
            row = _owned(conn, ctx, prompt_id)
            if row is None:
                return False
            # Versions go by cascade; runs keep their metrics with prompt_id set to NULL
            conn.execute(delete(prompts).where(prompts.c.id == prompt_id))
            audit(ctx, "prompt.delete", "prompt", prompt_id, {"name": row["name"]}, conn=conn)
        return True

    @staticmethod
    def update_prompt(ctx: AuthContext, prompt_id: str, name: Optional[str] = None,
                      description: Optional[str] = None, section: Optional[str] = None,
                      tags: Optional[List[str]] = None, is_favorite: Optional[bool] = None) -> Optional[Dict[str, Any]]:
        values = {k: v for k, v in dict(name=name, description=description, section=section,
                                         tags=tags, is_favorite=is_favorite).items() if v is not None}
        with transaction() as conn:
            if _owned(conn, ctx, prompt_id) is None:
                return None
            if values:
                conn.execute(update(prompts).where(prompts.c.id == prompt_id)
                             .values(**values, updated_at=func.now()))
        return PromptRepository.get_prompt_by_id(ctx, prompt_id)

    @staticmethod
    def set_live_version(ctx: AuthContext, prompt_id: str, version: Optional[int]) -> Optional[Dict[str, Any]]:
        """Choose the version workflows use when they follow "Live". None: follow the latest version."""
        with transaction() as conn:
            row = _owned(conn, ctx, prompt_id)
            if row is None:
                return None
            if version is not None:
                exists = conn.execute(select(prompt_versions.c.id).where(
                    prompt_versions.c.prompt_id == prompt_id, prompt_versions.c.version_number == version)).first()
                if exists is None:
                    raise ValueError(f"Version {version} doesn't exist.")
            conn.execute(update(prompts).where(prompts.c.id == prompt_id)
                         .values(live_version=version, updated_at=func.now()))
            audit(ctx, "prompt.live", "prompt", prompt_id, {"version": version}, conn=conn)
        return PromptRepository.get_prompt_by_id(ctx, prompt_id)

    @staticmethod
    def get_usage(ctx: AuthContext, prompt_id: str) -> List[Dict[str, Any]]:
        """Workflows in the workspace whose draft or published version has a step using this prompt."""
        if not _is_uuid(prompt_id):
            return []
        needle = f'%"prompt_id": "{prompt_id}"%'
        published = workflow_versions.alias("published")
        q = (
            select(workflows.c.id, workflows.c.name, workflows.c.published_version, workflows.c.draft_definition,
                   published.c.definition.label("published_definition"))
            .select_from(workflows.outerjoin(published, and_(published.c.workflow_id == workflows.c.id,
                                                             published.c.version == workflows.c.published_version)))
            .where(workflows.c.workspace_id == ctx.workspace_id, workflows.c.status != "archived")
            .where(cast(workflows.c.draft_definition, String).like(needle)
                   | cast(published.c.definition, String).like(needle))
            .order_by(workflows.c.name)
        )
        with transaction() as conn:
            rows = conn.execute(q).mappings().all()
        out = []
        for r in rows:
            steps = _library_steps(r["published_definition"], prompt_id) or _library_steps(r["draft_definition"], prompt_id)
            out.append({"workflow_id": str(r["id"]), "name": r["name"], "published_version": r["published_version"],
                        "in_published": bool(_library_steps(r["published_definition"], prompt_id)),
                        "versions": sorted({s for s in steps}, key=lambda v: (v is not None, v or 0))})
        return out

    @staticmethod
    def record_run(ctx: AuthContext, prompt_id: Optional[str], version_id: Optional[str], provider: str,
                   model: str, latency_ms: float, input_tokens: int, output_tokens: int, total_tokens: int,
                   estimated_cost_usd: float, status: str, output_text: str) -> Dict[str, Any]:
        with transaction() as conn:
            # Only link the run to a prompt in this workspace
            if prompt_id and _owned(conn, ctx, prompt_id) is None:
                prompt_id = None
            row = conn.execute(
                insert(prompt_runs).values(
                    workspace_id=ctx.workspace_id, user_id=ctx.user_id, prompt_id=prompt_id,
                    version_id=version_id, provider=provider, model=model, latency_ms=latency_ms,
                    input_tokens=input_tokens, output_tokens=output_tokens, total_tokens=total_tokens,
                    estimated_cost_usd=estimated_cost_usd, status=status, output_text=output_text,
                ).returning(prompt_runs.c.id, prompt_runs.c.created_at)
            ).one()
            audit(ctx, "llm.call", "prompt_run", row.id,
                  {"provider": provider, "model": model, "tokens": total_tokens,
                   "cost_usd": estimated_cost_usd, "status": status}, conn=conn)
        return {
            "id": str(row.id), "prompt_id": prompt_id, "version_id": version_id, "provider": provider,
            "model": model, "latency_ms": latency_ms, "input_tokens": input_tokens,
            "output_tokens": output_tokens, "total_tokens": total_tokens,
            "estimated_cost_usd": estimated_cost_usd, "status": status, "output_text": output_text,
            "timestamp": _iso(row.created_at),
        }

    @staticmethod
    def get_runs(ctx: AuthContext, prompt_id: Optional[str] = None, limit: int = 20) -> List[Dict[str, Any]]:
        q = select(prompt_runs).where(prompt_runs.c.workspace_id == ctx.workspace_id)
        if prompt_id:
            q = q.where(prompt_runs.c.prompt_id == prompt_id)
        with transaction() as conn:
            rows = conn.execute(q.order_by(prompt_runs.c.created_at.desc()).limit(min(max(limit, 1), 100))).mappings().all()
        return [{
            "id": str(r["id"]), "prompt_id": str(r["prompt_id"]) if r["prompt_id"] else None,
            "version_id": str(r["version_id"]) if r["version_id"] else None, "provider": r["provider"],
            "model": r["model"], "latency_ms": r["latency_ms"], "input_tokens": r["input_tokens"],
            "output_tokens": r["output_tokens"], "total_tokens": r["total_tokens"],
            "estimated_cost_usd": r["estimated_cost_usd"], "status": r["status"],
            "output_text": r["output_text"], "timestamp": _iso(r["created_at"]),
        } for r in rows]


def _library_steps(definition: Optional[Dict[str, Any]], prompt_id: str) -> List[Optional[int]]:
    """The version setting (None: live) of each library-prompt step in a workflow definition that uses this prompt."""
    if not isinstance(definition, dict):
        return []
    return [(n.get("config") or {}).get("version") for n in definition.get("nodes") or []
            if n.get("type") == "ai.library_prompt" and (n.get("config") or {}).get("prompt_id") == prompt_id]


def version_for_workspace(workspace_id: str, prompt_id: str, version: Optional[int] = None) -> Dict[str, Any]:
    """A prompt version for the workflow engine, which runs without a signed-in user.
    version None: the prompt's live version. Raises LookupError with a message for the user."""
    if not _is_uuid(prompt_id):
        raise LookupError("Choose a prompt from the library.")
    with transaction() as conn:
        row = conn.execute(select(prompts).where(prompts.c.id == prompt_id,
                                                 prompts.c.workspace_id == workspace_id)).mappings().first()
        if row is None:
            raise LookupError("The library prompt this step uses was deleted. Choose another one.")
        number = version or row["live_version"] or row["latest_version"]
        v = conn.execute(select(prompt_versions).where(prompt_versions.c.prompt_id == prompt_id,
                                                       prompt_versions.c.version_number == number)).mappings().first()
    if v is None:
        raise LookupError(f"Version {number} of “{row['name']}” doesn't exist any more.")
    return {"prompt_id": prompt_id, "name": row["name"], "version": number,
            "system_prompt": v["system_prompt"] or "", "user_prompt": v["user_prompt"]}
