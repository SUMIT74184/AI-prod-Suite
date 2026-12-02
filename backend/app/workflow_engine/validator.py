"""
workflow_engine/validator.py
============================
Decides whether a definition can run. Called on publish and before a run of
the draft, so a published version is known to be runnable.

Each problem is {"node_id", "field", "message"}; node_id lets the canvas mark
the step, field the input in the inspector. Checks:

    structure      the JSON matches schema.py (ids, limits, known keys)
    blocks         every type exists and is available
    trigger        exactly one, and nothing points into it
    edges          known endpoints, no self-loops, no duplicates; a condition's edges name
                   their exit (true/false) and other steps' edges don't
    cycles         the graph is acyclic
    reachability   every step can be reached from the trigger
    config         every config passes its block's schema
    templates      every {{reference}} points at the trigger, run, an upstream step, or (in
                   fields that allow it) an existing workspace secret
"""

from typing import Any, Dict, List, Optional, Tuple, Union

from pydantic import ValidationError

from app.workflow_engine.registry import get_block
from app.workflow_engine.schema import Definition, MAX_NODES
from app.workflow_engine.templating import check_ref, find_refs

Issue = Dict[str, Optional[str]]


def _issue(message: str, node_id: Optional[str] = None, field: Optional[str] = None) -> Issue:
    return {"node_id": node_id, "field": field, "message": message}


def parse(raw: Union[Dict[str, Any], Definition]) -> Tuple[Optional[Definition], List[Issue]]:
    if isinstance(raw, Definition):
        return raw, []
    try:
        return Definition.model_validate(raw), []
    except ValidationError as exc:
        issues = []
        for err in exc.errors()[:20]:
            loc = err["loc"]
            node_id = None
            if len(loc) >= 2 and loc[0] == "nodes" and isinstance(loc[1], int):
                nodes = raw.get("nodes") if isinstance(raw, dict) else None
                if isinstance(nodes, list) and loc[1] < len(nodes) and isinstance(nodes[loc[1]], dict):
                    node_id = nodes[loc[1]].get("id")
            where = ".".join(str(p) for p in loc[2:]) if node_id else ".".join(str(p) for p in loc)
            issues.append(_issue(f"{where}: {err['msg']}" if where else err["msg"], node_id,
                                 str(loc[2]) if node_id and len(loc) > 2 else None))
        return None, issues


def config_issues(node_id: str, block, config: Dict[str, Any]) -> List[Issue]:
    try:
        block.Config.model_validate(config)
        return []
    except ValidationError as exc:
        out = []
        for err in exc.errors()[:10]:
            field = ".".join(str(p) for p in err["loc"]) or None
            msg = err["msg"].removeprefix("Value error, ")
            out.append(_issue(f"{field}: {msg}" if field else msg, node_id, field))
        return out


def validate(raw: Union[Dict[str, Any], Definition], secret_names: Optional[set] = None) -> List[Issue]:
    """All problems with a definition. secret_names: the workspace's secrets, to check that
    {{secrets.X}} exists (None skips that check)."""
    defn, issues = parse(raw)
    if defn is None:
        return issues
    if not defn.nodes:
        return [_issue("Add a trigger to start the workflow.")]
    if len(defn.nodes) > MAX_NODES:
        issues.append(_issue(f"A workflow can have at most {MAX_NODES} steps."))

    ids = [n.id for n in defn.nodes]
    for dup in sorted({i for i in ids if ids.count(i) > 1}):
        issues.append(_issue(f"Two steps share the id '{dup}'.", dup))
    known = set(ids)

    # Blocks and the trigger
    triggers = []
    for n in defn.nodes:
        block = get_block(n.type)
        if block is None:
            issues.append(_issue(f"Unknown block type '{n.type}'.", n.id, "type"))
            continue
        reason = block.unavailable_reason()
        if reason:
            issues.append(_issue(f"{block.name}: {reason}. Remove this step to run or publish.", n.id, "type"))
        if block.kind == "trigger":
            triggers.append(n.id)
    if not triggers:
        issues.append(_issue("Add a trigger to start the workflow."))
    for extra in triggers[1:]:
        issues.append(_issue("A workflow can have only one trigger.", extra, "type"))
    trigger_id = triggers[0] if triggers else None

    # Edges
    seen = set()
    types = {n.id: n.type for n in defn.nodes}
    for e in defn.edges:
        if e.source not in known or e.target not in known:
            issues.append(_issue(f"A connection points to a step that doesn't exist ({e.source} → {e.target}).",
                                 e.source if e.source in known else e.target if e.target in known else None))
            continue
        if e.source == e.target:
            issues.append(_issue("A step can't connect to itself.", e.source))
        if (e.source, e.target) in seen:
            issues.append(_issue("The same connection appears twice.", e.target))
        seen.add((e.source, e.target))
        if types.get(e.source) == "logic.condition":
            if e.source_handle is None:
                issues.append(_issue("Connect from the condition's Yes or No exit.", e.source))
        elif e.source_handle is not None:
            issues.append(_issue("Only a condition has Yes and No exits.", e.source))
        if e.target in triggers:
            issues.append(_issue("Nothing can run before the trigger.", e.target))

    # Cycles (Kahn's algorithm over the valid edges)
    parents = defn.parents()
    children = defn.children()
    indegree = {n: len([p for p in parents[n] if p != n]) for n in known}
    queue = [n for n, d in indegree.items() if d == 0]
    while queue:
        n = queue.pop()
        for c in children[n]:
            if c != n:
                indegree[c] -= 1
                if indegree[c] == 0:
                    queue.append(c)
    in_cycle = sorted(n for n, d in indegree.items() if d > 0)
    if in_cycle:
        issues.append(_issue(f"These steps form a loop: {', '.join(in_cycle)}.", in_cycle[0]))

    # Reachability from the trigger
    if trigger_id and not in_cycle:
        reachable = {trigger_id} | defn.descendants(trigger_id)
        for n in defn.nodes:
            if n.id not in reachable:
                issues.append(_issue("This step isn't connected to the trigger.", n.id))

    # Configs and templates
    for n in defn.nodes:
        block = get_block(n.type)
        if block is None or not block.is_available():
            continue
        issues.extend(config_issues(n.id, block, n.config))
        for field, msg in block.workspace_issues(n.config, secret_names):
            issues.append(_issue(msg, n.id, field))
        if trigger_id and not in_cycle:
            upstream = defn.ancestors(n.id)
            allowed = block.secret_fields()
            for field, value in block.with_defaults(n.config).items():
                for ref in find_refs(value):
                    for msg in check_ref(ref, upstream, trigger_id, n.id, secrets_ok=field in allowed,
                                         secret_names=secret_names):
                        issues.append(_issue(msg, n.id, field))
    return issues
