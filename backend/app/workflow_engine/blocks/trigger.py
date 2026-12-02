"""Triggers: what starts a run, and what its first step's output is."""

import asyncio
import os
from datetime import datetime, timezone
from typing import Any, Dict, List, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.documents import parse_file
from app.workflow_engine import cron, store
from app.workflow_engine.registry import Block, BlockError, StepContext, register

class InputField(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]{0,39}$", description="Key used as {{trigger.<name>}}")
    label: str = Field(default="", max_length=80)
    type: Literal["text", "textarea", "number", "boolean"] = "text"
    required: bool = True


class ManualConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fields: List[InputField] = Field(
        default_factory=lambda: [InputField(name="text", label="Text", type="textarea")],
        max_length=20, title="Input fields", description="Asked for when the run starts")


@register
class ManualTrigger(Block):
    type = "trigger.manual"
    kind = "trigger"
    name = "Run manually"
    description = "Start from the Run button, with an optional form"
    icon = "mouse-pointer-click"
    Config = ManualConfig
    output_schema = {"type": "object", "description": "One field per input field"}

    def validate_input(self, config: ManualConfig, run_input: Dict[str, Any], workspace_id: str) -> List[str]:
        problems = []
        for f in config.fields:
            value = run_input.get(f.name)
            if value is None or value == "":
                if f.required:
                    problems.append(f"'{f.label or f.name}' is required.")
                continue
            if f.type == "number" and (isinstance(value, bool) or not isinstance(value, (int, float))):
                problems.append(f"'{f.label or f.name}' must be a number.")
            elif f.type == "boolean" and not isinstance(value, bool):
                problems.append(f"'{f.label or f.name}' must be true or false.")
            elif f.type in ("text", "textarea") and not isinstance(value, str):
                problems.append(f"'{f.label or f.name}' must be text.")
            elif isinstance(value, str) and len(value) > 200_000:
                problems.append(f"'{f.label or f.name}' is too long (200,000 characters at most).")
        return problems

    async def run(self, ctx: StepContext, config: ManualConfig) -> Dict[str, Any]:
        if not config.fields:
            return dict(ctx.run_input)
        return {f.name: ctx.run_input.get(f.name) for f in config.fields}


class FileUploadConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    accept: List[Literal["pdf", "docx", "txt", "md", "csv", "json"]] = Field(
        default_factory=lambda: ["pdf", "docx", "txt"], min_length=1, title="Accepted file types")
    max_chars: int = Field(default=100_000, ge=1_000, le=500_000, title="Keep at most this many characters")


@register
class FileUploadTrigger(Block):
    type = "trigger.file_upload"
    kind = "trigger"
    name = "Upload a document"
    description = "Start from a PDF, Word or text file"
    icon = "upload"
    Config = FileUploadConfig
    output_schema = {"type": "object", "properties": {
        "file_id": {"type": "string"}, "name": {"type": "string"}, "mime": {"type": "string"},
        "size": {"type": "integer"}, "text": {"type": "string"}, "truncated": {"type": "boolean"}}}

    def validate_input(self, config: FileUploadConfig, run_input: Dict[str, Any], workspace_id: str) -> List[str]:
        file_id = run_input.get("file_id")
        if not isinstance(file_id, str) or not file_id:
            return ["Upload a file to start this workflow."]
        row = store.get_file(workspace_id, file_id)
        if row is None:
            return ["That file wasn't found. Upload it again."]
        ext = os.path.splitext(row["name"])[1].lower().lstrip(".")
        if ext not in config.accept:
            return [f"This workflow accepts {', '.join(config.accept)} files, not .{ext}."]
        return []

    async def run(self, ctx: StepContext, config: FileUploadConfig) -> Dict[str, Any]:
        row = store.get_file(ctx.workspace_id, str(ctx.run_input.get("file_id") or ""))
        if row is None:
            raise BlockError("The uploaded file is gone.")
        try:
            text = await asyncio.to_thread(parse_file, str(store.file_path(row)),
                                           tuple(f".{t}" for t in config.accept))
        except Exception as exc:
            raise BlockError(f"Couldn't read {row['name']}: {exc}")
        text = text.strip()
        if not text:
            raise BlockError(f"No text found in {row['name']}. Scanned PDFs aren't supported yet.")
        return {"file_id": str(row["id"]), "name": row["name"], "mime": row["mime"], "size": row["size"],
                "text": text[:config.max_chars], "truncated": len(text) > config.max_chars}


class WebhookConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    require_signature: bool = Field(default=False, title="Require a signature",
                                    description="Callers sign the body with HMAC-SHA256 in X-Signature-256")
    signature_secret: str = Field(default="", pattern=r"^$|^[A-Z][A-Z0-9_]{0,63}$", title="Signing secret",
                                  description="Name of a workspace secret, e.g. WEBHOOK_KEY")


@register
class WebhookTrigger(Block):
    type = "trigger.webhook"
    kind = "trigger"
    name = "Webhook"
    description = "Start when another service calls a URL"
    icon = "webhook"
    Config = WebhookConfig
    output_schema = {"type": "object", "properties": {
        "body": {}, "query": {"type": "object"}, "headers": {"type": "object"}, "received_at": {"type": "string"}}}

    def workspace_issues(self, cfg: Dict[str, Any], secret_names) -> List[tuple]:
        if not cfg.get("require_signature"):
            return []
        name = cfg.get("signature_secret") or ""
        if not name:
            return [("signature_secret", "Choose the secret callers sign with.")]
        if secret_names is not None and name not in secret_names:
            return [("signature_secret", f"There's no secret called {name} in this workspace.")]
        return []

    def validate_input(self, config: WebhookConfig, run_input: Dict[str, Any], workspace_id: str) -> List[str]:
        extra = set(run_input) - {"body", "query", "headers", "received_at"}
        return [f"A webhook run's input has body, query and headers, not {', '.join(sorted(extra))}."] if extra else []

    async def run(self, ctx: StepContext, config: WebhookConfig) -> Dict[str, Any]:
        return {"body": ctx.run_input.get("body"), "query": ctx.run_input.get("query") or {},
                "headers": ctx.run_input.get("headers") or {},
                "received_at": ctx.run_input.get("received_at") or datetime.now(timezone.utc).isoformat()}


class ScheduleConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cron: str = Field(default="0 9 * * mon-fri", max_length=100, title="When (cron)",
                      description="minute hour day month weekday, e.g. 0 9 * * mon-fri = 9:00 on weekdays")
    timezone: str = Field(default="UTC", max_length=64, title="Time zone", description="e.g. Asia/Kolkata")

    @model_validator(mode="after")
    def _valid(self):
        try:
            cron.check(self.cron, self.timezone)
        except cron.CronError as exc:
            raise ValueError(str(exc))
        return self


@register
class ScheduleTrigger(Block):
    type = "trigger.schedule"
    kind = "trigger"
    name = "Schedule"
    description = "Start on a timetable"
    icon = "clock"
    Config = ScheduleConfig
    output_schema = {"type": "object", "properties": {"scheduled_for": {"type": "string"},
                                                      "fired_at": {"type": "string"}}}

    def validate_input(self, config: ScheduleConfig, run_input: Dict[str, Any], workspace_id: str) -> List[str]:
        return []

    async def run(self, ctx: StepContext, config: ScheduleConfig) -> Dict[str, Any]:
        now = datetime.now(timezone.utc).isoformat()
        return {"scheduled_for": ctx.run_input.get("scheduled_for") or now,
                "fired_at": ctx.run_input.get("fired_at") or now}
