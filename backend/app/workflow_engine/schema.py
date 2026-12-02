"""
workflow_engine/schema.py
=========================
The workflow definition: the contract between the canvas, the API and the engine.

    {
      "schema_version": 1,
      "nodes": [{"id": "extract", "type": "ai.prompt", "name": "Extract skills",
                 "config": {...}, "position": {"x": 0, "y": 140},
                 "retry": {"max_attempts": 2}, "timeout_s": 60, "on_error": "fail"}],
      "edges": [{"source": "trigger", "target": "extract"}]
    }

`type` is a stable block key and decides behaviour; `name` is a free label.
`position` is only for the canvas. Drafts may be incomplete (configs are not
checked here); validator.py decides whether a definition can run.
"""

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

MAX_NODES = 50
MAX_EDGES = 200
MAX_DEFINITION_BYTES = 512 * 1024     # the saved JSON; values filled in at run time can be larger
NODE_ID_PATTERN = r"^[A-Za-z0-9_-]{1,64}$"


class Position(BaseModel):
    x: float = 0
    y: float = 0


class Retry(BaseModel):
    model_config = ConfigDict(extra="forbid")
    max_attempts: int = Field(default=1, ge=1, le=5)
    backoff_s: float = Field(default=2.0, ge=0, le=60)


class Node(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=NODE_ID_PATTERN)
    type: str = Field(min_length=1, max_length=64)
    name: str = Field(default="", max_length=120)
    config: Dict[str, Any] = Field(default_factory=dict)
    position: Position = Field(default_factory=Position)
    retry: Optional[Retry] = None            # None: the block's default
    timeout_s: Optional[int] = Field(default=None, ge=1, le=900)
    on_error: Literal["fail", "continue"] = "fail"


class Edge(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: Optional[str] = Field(default=None, max_length=200)
    source: str = Field(pattern=NODE_ID_PATTERN)
    target: str = Field(pattern=NODE_ID_PATTERN)
    source_handle: Optional[Literal["true", "false"]] = None   # which exit of a condition step


class Definition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal[1] = 1
    nodes: List[Node] = Field(default_factory=list, max_length=MAX_NODES)
    edges: List[Edge] = Field(default_factory=list, max_length=MAX_EDGES)

    def node(self, node_id: str) -> Optional[Node]:
        return next((n for n in self.nodes if n.id == node_id), None)

    def parents(self) -> Dict[str, List[str]]:
        """Edges to or from a missing step are ignored (the validator reports them)."""
        out: Dict[str, List[str]] = {n.id: [] for n in self.nodes}
        for e in self.edges:
            if e.target in out and e.source in out and e.source not in out[e.target]:
                out[e.target].append(e.source)
        return out

    def children(self) -> Dict[str, List[str]]:
        out: Dict[str, List[str]] = {n.id: [] for n in self.nodes}
        for e in self.edges:
            if e.source in out and e.target in out and e.target not in out[e.source]:
                out[e.source].append(e.target)
        return out

    def ancestors(self, node_id: str) -> set:
        parents, seen, stack = self.parents(), set(), list(self.parents().get(node_id, []))
        while stack:
            n = stack.pop()
            if n not in seen:
                seen.add(n)
                stack.extend(parents.get(n, []))
        return seen

    def descendants(self, node_id: str) -> set:
        children, seen, stack = self.children(), set(), list(self.children().get(node_id, []))
        while stack:
            n = stack.pop()
            if n not in seen:
                seen.add(n)
                stack.extend(children.get(n, []))
        return seen


EMPTY_DEFINITION: Dict[str, Any] = {"schema_version": 1, "nodes": [], "edges": []}
