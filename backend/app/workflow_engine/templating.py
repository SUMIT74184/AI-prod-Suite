"""
workflow_engine/templating.py
=============================
Resolves {{path}} references in a step's config.

    {{trigger.text}}                     the trigger step's output
    {{steps.extract.output.skills}}      an upstream step's output
    {{steps.extract.output.skills.0}}    list items by index
    {{run.id}}                           run.id, run.workflow_id, run.version, run.started_at
    {{secrets.ATS_TOKEN}}                a workspace secret; only in fields that allow it
                                         (HTTP URL, headers, body), never sent to the model or shown

A string that is exactly one reference keeps the value's type (a list stays a
list); references inside longer text are converted to text (JSON for lists
and objects). The resolver only follows paths, it never evaluates code, and a
resolved value is never scanned again, so text coming out of a step (an LLM
reply, an HTTP body) can't inject new references.
"""

import json
import re
from typing import Any, Dict, Iterator, List, Optional

TEMPLATE = re.compile(r"\{\{\s*([A-Za-z0-9_\-]+(?:\.[A-Za-z0-9_\-]+)*)\s*\}\}")
WHOLE = re.compile(r"^\s*\{\{\s*([A-Za-z0-9_\-]+(?:\.[A-Za-z0-9_\-]+)*)\s*\}\}\s*$")
ROOTS = ("trigger", "steps", "run", "secrets")
SECRET_NAME = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")
MASK = "••••••"
RUN_FIELDS = ("id", "workflow_id", "version", "started_at")


class TemplateError(ValueError):
    pass


def find_refs(value: Any) -> Iterator[str]:
    """Every reference path in a config value (strings inside dicts and lists, recursively)."""
    if isinstance(value, str):
        for m in TEMPLATE.finditer(value):
            yield m.group(1)
    elif isinstance(value, dict):
        for v in value.values():
            yield from find_refs(v)
    elif isinstance(value, list):
        for v in value:
            yield from find_refs(v)


def lookup(path: str, scope: Dict[str, Any]) -> Any:
    parts = path.split(".")
    if parts[0] not in scope:
        raise TemplateError(f"{{{{{path}}}}}: unknown name '{parts[0]}'")
    current: Any = scope[parts[0]]
    walked = [parts[0]]
    for part in parts[1:]:
        if isinstance(current, dict) and part in current:
            current = current[part]
        elif isinstance(current, list) and part.isdigit() and int(part) < len(current):
            current = current[int(part)]
        else:
            where = ".".join(walked)
            if isinstance(current, dict):
                keys = ", ".join(list(current)[:8]) or "none"
                raise TemplateError(f"{{{{{path}}}}}: {where} has no field '{part}' (fields: {keys})")
            raise TemplateError(f"{{{{{path}}}}}: {where} is {_kind(current)}, not an object")
        walked.append(part)
    return current


def _kind(v: Any) -> str:
    if v is None:
        return "empty"
    if isinstance(v, list):
        return f"a list of {len(v)}"
    return f"a {type(v).__name__}"


def _as_text(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, str):
        return v
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    return json.dumps(v, ensure_ascii=False)


def resolve(value: Any, scope: Dict[str, Any]) -> Any:
    """A copy of `value` with every reference replaced. Raises TemplateError for a missing path."""
    if isinstance(value, str):
        whole = WHOLE.match(value)
        if whole:
            return lookup(whole.group(1), scope)
        return TEMPLATE.sub(lambda m: _as_text(lookup(m.group(1), scope)), value)
    if isinstance(value, dict):
        return {k: resolve(v, scope) for k, v in value.items()}
    if isinstance(value, list):
        return [resolve(v, scope) for v in value]
    return value


def check_ref(path: str, upstream: set, trigger_id: str, node_id: str, *, secrets_ok: bool = False,
              secret_names: Optional[set] = None) -> List[str]:
    """Problems with one reference, for the validator. `upstream` = ancestors of the node.
    secret_names: the workspace's secrets, or None to skip the existence check."""
    parts = path.split(".")
    root = parts[0]
    if root not in ROOTS:
        return [f"{{{{{path}}}}}: unknown name '{root}'. Use trigger, steps, run or secrets."]
    if root == "secrets":
        if not secrets_ok:
            return [f"{{{{{path}}}}}: secrets can only be used in an HTTP request's URL, headers or body."]
        if len(parts) != 2 or not SECRET_NAME.match(parts[1]):
            return [f"{{{{{path}}}}}: write secrets.NAME, with NAME in capitals, e.g. secrets.API_TOKEN."]
        if secret_names is not None and parts[1] not in secret_names:
            return [f"{{{{{path}}}}}: there's no secret called {parts[1]} in this workspace."]
        return []
    if root == "trigger":
        if node_id == trigger_id:
            return [f"{{{{{path}}}}}: the trigger can't read its own output."]
        return []
    if root == "run":
        if len(parts) != 2 or parts[1] not in RUN_FIELDS:
            return [f"{{{{{path}}}}}: run has {', '.join(RUN_FIELDS)}."]
        return []
    # steps.<id>.output...
    if len(parts) < 3 or parts[2] != "output":
        return [f"{{{{{path}}}}}: write steps.<step id>.output…"]
    step = parts[1]
    if step == node_id:
        return [f"{{{{{path}}}}}: a step can't read its own output."]
    if step not in upstream:
        return [f"{{{{{path}}}}}: '{step}' isn't a step that runs before this one."]
    return []


def secret_refs(value: Any) -> List[str]:
    return sorted({p.split(".")[1] for p in find_refs(value) if p.startswith("secrets.") and p.count(".") == 1})


def mask(value: Any, secrets: Dict[str, str]) -> Any:
    """A copy of `value` with every secret value replaced, for anything stored or shown."""
    if not secrets:
        return value
    pairs = sorted(((v, k) for k, v in secrets.items() if v and len(v) >= 4), key=lambda p: -len(p[0]))
    if not pairs:
        return value

    def one(v: Any) -> Any:
        if isinstance(v, str):
            for secret, _name in pairs:
                if secret in v:
                    v = v.replace(secret, MASK)
            return v
        if isinstance(v, dict):
            return {k: one(x) for k, x in v.items()}
        if isinstance(v, list):
            return [one(x) for x in v]
        return v
    return one(value)
