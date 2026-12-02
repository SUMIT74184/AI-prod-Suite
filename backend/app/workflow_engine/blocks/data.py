"""
Data blocks: reshape values, check them, and keep them in workspace tables.
No code runs here: mapping uses {{references}}, filtering one fixed operator.
"""

import asyncio
import json
import re
from typing import Any, Dict, List, Literal, Optional

import jsonschema
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.workflow_engine import store
from app.workflow_engine.ops import UNARY, Operator, compare
from app.workflow_engine.registry import Block, BlockError, StepContext, register

TABLE_NAME = r"^[a-z][a-z0-9_]{0,39}$"
MAX_ROW_BYTES = 64 * 1024


def _field(item: Any, path: str) -> Any:
    """item['a']['b'] for path 'a.b'; None when missing."""
    for part in path.split(".") if path else []:
        if isinstance(item, dict):
            item = item.get(part)
        elif isinstance(item, list) and part.isdigit() and int(part) < len(item):
            item = item[int(part)]
        else:
            return None
    return item


# ---------------------------------------------------------------------------
# Transform
# ---------------------------------------------------------------------------

class TransformConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["object", "list"] = Field(default="object", title="Make",
                                            description="object: new fields from references. list: filter a list")
    fields: Dict[str, Any] = Field(default_factory=dict, title="Fields",
                                   description="Name → value, e.g. skills → {{steps.extract.output.skills}}",
                                   json_schema_extra={"template": True})
    items: Any = Field(default=None, title="List", description="A reference to a list, e.g. {{steps.read.output.rows}}",
                       json_schema_extra={"template": True})
    where_field: str = Field(default="", max_length=200, title="Keep items whose field",
                             description="e.g. data.score. Leave empty to keep everything")
    operator: Operator = Field(default="equals", title="Is")
    compare_to: Any = Field(default=None, title="Compare with", json_schema_extra={"template": True})
    pick: List[str] = Field(default_factory=list, max_length=20, title="Keep only these fields")
    limit: int = Field(default=0, ge=0, le=1000, title="At most (0: all)")

    @field_validator("fields")
    @classmethod
    def _names(cls, v: Dict[str, Any]) -> Dict[str, Any]:
        bad = [k for k in v if not re.match(r"^[A-Za-z_][A-Za-z0-9_]{0,39}$", k)]
        if bad:
            raise ValueError(f"Field names use letters, digits and _: {', '.join(bad[:3])}")
        return v

    @model_validator(mode="after")
    def _complete(self):
        if self.mode == "object" and not self.fields:
            raise ValueError("Add at least one field.")
        if self.mode == "list" and (self.items is None or self.items == ""):
            raise ValueError("Say which list to filter.")
        return self


@register
class Transform(Block):
    type = "data.transform"
    kind = "data"
    name = "Transform data"
    description = "Build new fields, or filter a list"
    icon = "arrow-right-left"
    Config = TransformConfig
    output_schema = {"type": "object", "description": "object: your fields. list: {items, count}"}

    async def run(self, ctx: StepContext, config: TransformConfig) -> Dict[str, Any]:
        if config.mode == "object":
            return dict(config.fields)
        items = config.items
        if isinstance(items, dict) and isinstance(items.get("rows"), list):
            items = items["rows"]
        if not isinstance(items, list):
            raise BlockError(f"The list to filter is {type(items).__name__}, not a list.")
        out = items
        if config.where_field.strip():
            out = [i for i in out if compare(_field(i, config.where_field.strip()), config.operator, config.compare_to)]
        if config.pick:
            out = [{p: _field(i, p) for p in config.pick} if isinstance(i, dict) else i for i in out]
        if config.limit:
            out = out[:config.limit]
        return {"items": out, "count": len(out)}


# ---------------------------------------------------------------------------
# Validate
# ---------------------------------------------------------------------------

class ValidateConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: Any = Field(default="{{trigger}}", title="Value to check", json_schema_extra={"template": True})
    json_schema: Dict[str, Any] = Field(
        default_factory=lambda: {"type": "object", "required": ["text"], "properties": {"text": {"type": "string", "minLength": 1}}},
        title="Rules (JSON Schema)", description="e.g. required fields, types, minimum lengths",
        json_schema_extra={"ui": "json"})

    @field_validator("json_schema")
    @classmethod
    def _valid_schema(cls, v: Dict[str, Any]) -> Dict[str, Any]:
        try:
            jsonschema.Draft202012Validator.check_schema(v)
        except jsonschema.SchemaError as exc:
            raise ValueError(f"The rules aren't valid JSON Schema: {exc.message}")
        return v


@register
class Validate(Block):
    type = "data.validate"
    kind = "data"
    name = "Validate input"
    description = "Stop the run if data breaks the rules"
    icon = "file-check"
    Config = ValidateConfig
    output_schema = {"type": "object", "properties": {"valid": {"type": "boolean"}, "value": {}}}

    async def run(self, ctx: StepContext, config: ValidateConfig) -> Dict[str, Any]:
        validator = jsonschema.Draft202012Validator(config.json_schema)
        errors = sorted(validator.iter_errors(config.value), key=lambda e: list(e.absolute_path))
        if errors:
            parts = []
            for e in errors[:3]:
                where = ".".join(str(p) for p in e.absolute_path) or "the value"
                parts.append(f"{where}: {e.message}")
            more = f" (and {len(errors) - 3} more)" if len(errors) > 3 else ""
            raise BlockError("The data doesn't match the rules. " + "; ".join(parts) + more)
        return {"valid": True, "value": config.value}


# ---------------------------------------------------------------------------
# Workspace tables
# ---------------------------------------------------------------------------

class StoreWriteConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    table: str = Field(default="results", pattern=TABLE_NAME, title="Table",
                       description="Lower-case letters, digits and _. Created on first save")
    key: str = Field(default="", max_length=200, title="Key",
                     description="Optional. Saving again with the same key replaces that row",
                     json_schema_extra={"template": True})
    data: Any = Field(default_factory=lambda: {"text": "{{trigger.text}}"}, title="Row",
                      description="An object, e.g. {\"name\": \"{{trigger.name}}\"}",
                      json_schema_extra={"ui": "json", "template": True})


@register
class StoreWrite(Block):
    type = "data.store_write"
    kind = "data"
    name = "Save to table"
    description = "Keep a row in a workspace table"
    icon = "database"
    Config = StoreWriteConfig
    output_schema = {"type": "object", "properties": {"id": {"type": "string"}, "key": {"type": "string"},
                                                      "table": {"type": "string"}, "created": {"type": "boolean"}}}

    async def run(self, ctx: StepContext, config: StoreWriteConfig) -> Dict[str, Any]:
        if not isinstance(config.data, dict):
            raise BlockError(f"The row must be an object with fields, not {type(config.data).__name__}.")
        if len(json.dumps(config.data, default=str)) > MAX_ROW_BYTES:
            raise BlockError("A row can be 64 KB at most.")
        key = str(config.key).strip() or None
        try:
            row = await asyncio.to_thread(store.write_row, ctx.workspace_id, config.table, config.data, key,
                                          f"{ctx.run_id}:{ctx.node_id}")
        except store.TableLimit as exc:
            raise BlockError(str(exc))
        return {"id": str(row["id"]), "key": row["key"], "table": config.table, "created": bool(row["inserted"])}


class StoreReadConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    table: str = Field(default="results", pattern=TABLE_NAME, title="Table")
    key: str = Field(default="", max_length=200, title="Key", description="Optional: only the row with this key",
                     json_schema_extra={"template": True})
    where_field: str = Field(default="", max_length=200, title="Keep rows whose field",
                             description="A field of the row, e.g. status. Leave empty to keep all")
    operator: Operator = Field(default="equals", title="Is")
    compare_to: Any = Field(default=None, title="Compare with", json_schema_extra={"template": True})
    order: Literal["newest", "oldest"] = Field(default="newest", title="Order")
    limit: int = Field(default=50, ge=1, le=500, title="At most")
    fail_if_empty: bool = Field(default=False, title="Fail when nothing is found")


@register
class StoreRead(Block):
    type = "data.store_read"
    kind = "data"
    name = "Read from table"
    description = "Read rows from a workspace table"
    icon = "database"
    Config = StoreReadConfig
    output_schema = {"type": "object", "properties": {"rows": {"type": "array"}, "count": {"type": "integer"},
                                                      "first": {}}}

    async def run(self, ctx: StepContext, config: StoreReadConfig) -> Dict[str, Any]:
        key = str(config.key).strip() or None
        rows = await asyncio.to_thread(store.read_rows, ctx.workspace_id, config.table, key, config.order == "newest")
        if config.where_field.strip():
            if config.operator not in UNARY and config.compare_to in (None, ""):
                raise BlockError("Say what to compare the field with.")
            rows = [r for r in rows if compare(_field(r["data"], config.where_field.strip()), config.operator,
                                               config.compare_to)]
        rows = rows[:config.limit]
        if not rows and config.fail_if_empty:
            raise BlockError(f"No rows found in {config.table}.")
        out = [{"id": str(r["id"]), "key": r["key"], "data": r["data"], "created_at": r["created_at"].isoformat(),
                "updated_at": r["updated_at"].isoformat()} for r in rows]
        return {"rows": out, "count": len(out), "first": out[0]["data"] if out else None}
