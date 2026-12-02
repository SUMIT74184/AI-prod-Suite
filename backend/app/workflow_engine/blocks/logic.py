"""The condition block: one of two branches runs, the other is skipped."""

from typing import Any, Dict

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.workflow_engine.ops import UNARY, Operator, compare
from app.workflow_engine.registry import Block, StepContext, register


class ConditionConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: Any = Field(default="{{trigger.text}}", title="Check this value",
                       description="Usually a reference, e.g. {{steps.score.output.value}}",
                       json_schema_extra={"template": True})
    operator: Operator = Field(default="is_not_empty", title="Is")
    compare_to: Any = Field(default=None, title="Compare with",
                            description="Not needed for empty, true and false checks",
                            json_schema_extra={"template": True})

    @model_validator(mode="after")
    def _needs_other_side(self):
        if self.operator not in UNARY and (self.compare_to is None or self.compare_to == ""):
            raise ValueError("Say what to compare with.")
        return self


@register
class Condition(Block):
    type = "logic.condition"
    kind = "logic"
    name = "Condition"
    description = "Take the Yes or the No branch"
    icon = "git-branch"
    Config = ConditionConfig
    output_schema = {"type": "object", "properties": {"result": {"type": "boolean"}, "value": {}}}

    async def run(self, ctx: StepContext, config: ConditionConfig) -> Dict[str, Any]:
        return {"result": compare(config.value, config.operator, config.compare_to), "value": config.value}
