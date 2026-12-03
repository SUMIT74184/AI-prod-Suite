"""
The library prompt block: run a prompt from the workspace's Prompt Library,
with its {{variables}} filled from the workflow.

The step follows the prompt's live version (version empty) or pins one
version. Following live means an editor can improve the prompt in the
library and every workflow using it picks the change up on its next run;
pinning means the step never changes until someone edits it.

Variables are rendered with the Prompt Library's own parser, so the text sent
is the text tested in the library. The model is the workspace's workflow
model, like the AI step's.
"""

import asyncio
import json
from typing import Any, Dict, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.prompt_playground.repositories.prompt_repository import version_for_workspace
from app.prompt_playground.utils.variable_parser import render_prompt
from app.workflow_engine.blocks.ai import ask_model, reply_output
from app.workflow_engine.registry import Block, BlockError, StepContext, register

MAX_VARIABLE_CHARS = 60_000


class LibraryPromptConfig(BaseModel):
    # The canvas draws this config with its own form (prompt picker, versions, variables)
    model_config = ConfigDict(extra="forbid", json_schema_extra={"ui": "library_prompt"})
    prompt_id: str = Field(default="", max_length=64, title="Prompt")
    prompt_name: str = Field(default="", max_length=200, title="Prompt name",
                             description="Shown on the canvas; the prompt itself is found by id")
    version: Optional[int] = Field(default=None, ge=1, title="Version",
                                   description="Empty: the prompt's live version. A number: always that version")
    variables: Dict[str, Any] = Field(default_factory=dict, title="Variables",
                                      description="Name → value, e.g. text → {{trigger.text}}",
                                      json_schema_extra={"template": True})
    output_format: Literal["text", "json"] = Field(default="text", title="Output format")

    @field_validator("variables")
    @classmethod
    def _as_text(cls, v: Dict[str, Any]) -> Dict[str, Any]:
        # {{steps.x.output}} resolves to an object; the prompt gets it as JSON text
        return {k: (val if isinstance(val, str) else "" if val is None else json.dumps(val, ensure_ascii=False, indent=1))
                for k, val in v.items()}

    @model_validator(mode="after")
    def _needs_prompt(self):
        if not self.prompt_id:
            raise ValueError("Choose a prompt from the library.")
        return self


@register
class LibraryPrompt(Block):
    type = "ai.library_prompt"
    kind = "ai"
    name = "Library prompt"
    description = "Run a saved prompt from the Prompt Library"
    icon = "library"
    Config = LibraryPromptConfig
    default_attempts = 2
    default_timeout_s = 120
    output_schema = {"type": "object", "description": "text: {text}. json: the object the model returned"}

    async def run(self, ctx: StepContext, config: LibraryPromptConfig) -> Dict[str, Any]:
        try:
            saved = await asyncio.to_thread(version_for_workspace, ctx.workspace_id, config.prompt_id, config.version)
        except LookupError as exc:
            raise BlockError(str(exc), retryable=False)
        values = {k: v[:MAX_VARIABLE_CHARS] for k, v in config.variables.items()}
        system, missing_s = render_prompt(saved["system_prompt"], values)
        prompt, missing_u = render_prompt(saved["user_prompt"], values)
        missing = sorted(set(missing_s) | set(missing_u))
        if missing:
            raise BlockError(f"Fill in the prompt's variables: {', '.join(missing)}.", retryable=False)
        if not prompt.strip():
            raise BlockError("The prompt is empty.", retryable=False)
        if config.output_format == "json":
            system = (system + "\n\n" if system.strip() else "") + "Reply with one JSON object and nothing else."
        ctx.meta.update({"prompt": saved["name"], "prompt_version": saved["version"]})
        reply = await ask_model(ctx, system, prompt)
        return reply_output(reply, config.output_format)
