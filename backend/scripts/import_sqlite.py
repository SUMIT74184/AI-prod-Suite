"""
Import the old SQLite history (backend/data/chat_history.db) into Postgres.

Everything is placed in one user's personal workspace, because the old data
has no real owners (most rows say "demo-user"). Sign in to the app once first
so the user and workspace exist, then copy your user id (user_...) from the
Clerk dashboard or from GET /api/py/me.

    cd backend
    python -m scripts.import_sqlite --owner user_XXXXXXXX [--sqlite data/chat_history.db] [--dry-run]

Safe to run twice: rows that already exist are skipped.
"""

import argparse
import json
import sqlite3
import sys
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from app.config import DATABASE_PATH
from app.core.db import transaction
from app.core.schema import conversations, memberships, messages, prompt_runs, prompt_versions, prompts, workspaces


def _ts(value):
    if not value:
        return datetime.now(timezone.utc)
    dt = datetime.fromisoformat(str(value).replace("Z", ""))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


class _DryRun(Exception):
    """Raised to roll the import back after printing what it would do."""


def _added(conn, stmt) -> int:
    """Run an INSERT .. ON CONFLICT DO NOTHING and return 1 if a row was added."""
    return len(conn.execute(stmt.on_conflict_do_nothing().returning(stmt.table.c.id)).all())


def _json(value, default):
    try:
        return json.loads(value) if value else default
    except (TypeError, ValueError):
        return default


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--owner", required=True, help="Clerk user id that will own the imported data")
    ap.add_argument("--sqlite", default=DATABASE_PATH)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    src = sqlite3.connect(args.sqlite)
    src.row_factory = sqlite3.Row
    rows = {t: [dict(r) for r in src.execute(f"SELECT * FROM {t}")]
            for t in ("sessions", "messages", "prompts", "prompt_versions", "prompt_runs")}
    print("Found in SQLite:", {t: len(v) for t, v in rows.items()})

    try:
        _import(args, rows)
    except _DryRun:
        print("Dry run: nothing was saved.")
    return 0


def _import(args, rows) -> None:
    with transaction() as conn:
        ws = conn.execute(
            select(memberships.c.workspace_id)
            .join(workspaces, workspaces.c.id == memberships.c.workspace_id)
            .where(memberships.c.user_id == args.owner, workspaces.c.kind == "personal")
        ).scalar_one_or_none()
        if ws is None:
            raise SystemExit(f"No personal workspace for {args.owner}. Sign in to the app once, then run this again.")

        done = {}
        # Messages have no natural key, so they are only added for conversations
        # created by this run; running the import again adds nothing twice.
        new_conversations = {
            s["id"] for s in rows["sessions"]
            if _added(conn, insert(conversations).values(
                id=s["id"], workspace_id=ws, user_id=args.owner, title=s["title"],
                module=s["module"], created_at=_ts(s["created_at"])))
        }
        done["conversations"] = len(new_conversations)
        done["messages"] = 0
        for i, m in enumerate(rows["messages"]):
            if m["session_id"] not in new_conversations:
                continue
            # Old ids were random text; keep order by nudging identical timestamps
            created = _ts(m["timestamp"]).replace(microsecond=i % 1_000_000)
            conn.execute(insert(messages).values(conversation_id=m["session_id"], role=m["role"],
                                                 content=m["content"], created_at=created))
            done["messages"] += 1
        # Old prompt ids are UUIDs, so they can be kept and runs stay linked
        done["prompts"] = sum(_added(conn,
            insert(prompts).values(id=p["id"], workspace_id=ws, name=p["name"], description=p["description"],
                                   section=p["section"] or "My Prompts", tags=_json(p["tags"], []),
                                   is_favorite=bool(p["is_favorite"]), created_by=args.owner,
                                   status=p["status"] or "Draft", latest_version=p["latest_version"] or 1,
                                   created_at=_ts(p["created_at"]), updated_at=_ts(p["updated_at"])))
            for p in rows["prompts"])
        prompt_ids = {p["id"] for p in rows["prompts"]}
        done["prompt_versions"] = sum(_added(conn,
            insert(prompt_versions).values(id=v["id"], prompt_id=v["prompt_id"], version_number=v["version_number"],
                                           system_prompt=v["system_prompt"], user_prompt=v["user_prompt"],
                                           default_provider=v["default_provider"] or "OpenRouter",
                                           default_model=v["default_model"] or "",
                                           settings=_json(v["settings_json"], {}),
                                           variables_schema=_json(v["variables_schema"], []),
                                           created_at=_ts(v["created_at"])))
            for v in rows["prompt_versions"] if v["prompt_id"] in prompt_ids)
        version_ids = {v["id"] for v in rows["prompt_versions"]}
        done["prompt_runs"] = sum(_added(conn,
            insert(prompt_runs).values(id=r["id"], workspace_id=ws, user_id=args.owner,
                                       prompt_id=r["prompt_id"] if r["prompt_id"] in prompt_ids else None,
                                       version_id=r["version_id"] if r["version_id"] in version_ids else None,
                                       provider=r["provider"], model=r["model"], latency_ms=r["latency_ms"],
                                       input_tokens=r["input_tokens"], output_tokens=r["output_tokens"],
                                       total_tokens=r["total_tokens"], estimated_cost_usd=r["estimated_cost_usd"],
                                       status=r["status"] or "Success", output_text=r["output_text"],
                                       created_at=_ts(r["timestamp"])))
            for r in rows["prompt_runs"])

        print("Would import:" if args.dry_run else "Imported:", done)
        if args.dry_run:
            raise _DryRun()


if __name__ == "__main__":
    sys.exit(main())
