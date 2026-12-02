"""
workflow_engine/registry.py
===========================
The block base class and the catalog of block types.

A block has a stable type key ("ai.prompt"), a pydantic config model (its
JSON Schema drives the inspector form on the canvas), and one async run().
The frontend builds its picker and forms from GET /api/py/workflow-blocks,
so this file is the single list of blocks.

A block whose unavailable_reason() is set (email without SMTP settings) is
shown on the canvas but can't be run or published.
"""

import threading
from dataclasses import dataclass, field
from typing import Any, Callable, ClassVar, Dict, List, Optional, Type

from pydantic import BaseModel, ConfigDict

KINDS = ("trigger", "ai", "action", "data", "logic", "output")


class BlockError(Exception):
    """A step failed in a way worth telling the user. retryable: try again after back-off."""

    def __init__(self, message: str, retryable: bool = False):
        super().__init__(message)
        self.retryable = retryable


@dataclass
class StepContext:
    run_id: str
    workflow_id: str
    workspace_id: str
    node_id: str
    attempt: int
    run_input: Dict[str, Any]
    cancel: threading.Event                       # set on cancel or timeout; blocking calls watch it
    meta: Dict[str, Any] = field(default_factory=dict)   # stored on the step: model, tokens, ...
    use_llm_call: Callable[[], None] = lambda: None      # raises BlockError past the per-run budget


class Block:
    type: ClassVar[str]
    kind: ClassVar[str]
    name: ClassVar[str]
    description: ClassVar[str]
    icon: ClassVar[str] = "cog"                   # lucide icon name, kebab-case
    Config: ClassVar[Type[BaseModel]]
    output_schema: ClassVar[Dict[str, Any]] = {"type": "object"}
    available: ClassVar[bool] = True
    side_effects: ClassVar[bool] = False          # reaches outside (HTTP, email): may run twice after a crash
    default_attempts: ClassVar[int] = 1
    default_timeout_s: ClassVar[int] = 60
    presets: ClassVar[List[Dict[str, Any]]] = []

    @classmethod
    def unavailable_reason(cls) -> Optional[str]:
        """Why the block can't be used right now (not built yet, or the server lacks a setting)."""
        return None if cls.available else "Coming soon"

    @classmethod
    def is_available(cls) -> bool:
        return cls.unavailable_reason() is None

    @classmethod
    def secret_fields(cls) -> set:
        """Config fields that may contain {{secrets.*}}: marked secrets=True in the schema."""
        return {name for name, f in cls.Config.model_fields.items()
                if isinstance(f.json_schema_extra, dict) and f.json_schema_extra.get("secrets")}

    @classmethod
    def with_defaults(cls, config: Dict[str, Any]) -> Dict[str, Any]:
        """The saved config plus the defaults of fields it leaves out, so templates in
        defaults (an AI step's input is {{trigger.text}}) are resolved and checked too."""
        out: Dict[str, Any] = {}
        if cls.Config.model_config.get("extra") != "allow":
            for name, f in cls.Config.model_fields.items():
                if not f.is_required() and name not in config:
                    default = f.get_default(call_default_factory=True)
                    out[name] = default.model_dump(mode="json") if isinstance(default, BaseModel) else (
                        [d.model_dump(mode="json") if isinstance(d, BaseModel) else d for d in default]
                        if isinstance(default, list) else default)
        out.update(config)
        return out

    def workspace_issues(self, config: Dict[str, Any], secret_names: Optional[set]) -> List[tuple]:
        """Checks that need the workspace, as (field, message). secret_names None: skip."""
        return []

    def validate_input(self, config: BaseModel, run_input: Dict[str, Any], workspace_id: str) -> List[str]:
        """Triggers: problems with the input a run was started with."""
        return []

    async def run(self, ctx: StepContext, config: BaseModel) -> Dict[str, Any]:
        raise BlockError(f"{self.name} isn't available yet.")

    @classmethod
    def catalog_entry(cls) -> Dict[str, Any]:
        return {
            "type": cls.type, "kind": cls.kind, "name": cls.name, "description": cls.description,
            "icon": cls.icon, "available": cls.is_available(), "unavailable_reason": cls.unavailable_reason(),
            "side_effects": cls.side_effects,
            "default_attempts": cls.default_attempts, "default_timeout_s": cls.default_timeout_s,
            "config_schema": cls.Config.model_json_schema(),
            "default_config": cls.with_defaults({}),
            "output_schema": cls.output_schema, "presets": cls.presets,
        }


_REGISTRY: Dict[str, Block] = {}


def register(cls: Type[Block]) -> Type[Block]:
    assert cls.kind in KINDS, cls
    assert cls.type not in _REGISTRY, f"duplicate block type {cls.type}"
    _REGISTRY[cls.type] = cls()
    return cls


def _load() -> None:
    if not _REGISTRY:
        from app.workflow_engine import blocks  # noqa: F401  (registers on import)


def get_block(block_type: str) -> Optional[Block]:
    _load()
    return _REGISTRY.get(block_type)


def all_blocks() -> List[Block]:
    _load()
    return list(_REGISTRY.values())


def catalog() -> List[Dict[str, Any]]:
    return [b.catalog_entry() for b in all_blocks()]
