"""
workflow_engine/ops.py
======================
The comparisons shared by the condition block, list filtering in the
transform block, and the table read block. No code is evaluated: an operator
is one of a fixed list.
"""

from typing import Any, Literal, Tuple

Operator = Literal["equals", "not_equals", "contains", "not_contains", "greater_than", "less_than",
                   "at_least", "at_most", "is_empty", "is_not_empty", "is_true", "is_false"]
OPERATORS: Tuple[str, ...] = ("equals", "not_equals", "contains", "not_contains", "greater_than", "less_than",
                              "at_least", "at_most", "is_empty", "is_not_empty", "is_true", "is_false")
UNARY = ("is_empty", "is_not_empty", "is_true", "is_false")


def _number(v: Any):
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        try:
            return float(v.strip())
        except ValueError:
            return None
    return None


def _empty(v: Any) -> bool:
    return v is None or (isinstance(v, (str, list, dict)) and len(v) == 0) or (isinstance(v, str) and not v.strip())


def _truthy(v: Any) -> bool:
    if isinstance(v, str):
        return v.strip().lower() in ("true", "yes", "1", "y")
    return bool(v)


def _same(a: Any, b: Any) -> bool:
    na, nb = _number(a), _number(b)
    if na is not None and nb is not None:
        return na == nb
    if isinstance(a, str) and isinstance(b, str):
        return a.strip().lower() == b.strip().lower()
    if isinstance(a, bool) or isinstance(b, bool):
        return _truthy(a) == _truthy(b)
    return a == b


def compare(left: Any, op: str, right: Any = None) -> bool:
    """`left op right`. Text is compared without case; numbers in text count as numbers."""
    if op == "is_empty":
        return _empty(left)
    if op == "is_not_empty":
        return not _empty(left)
    if op == "is_true":
        return _truthy(left)
    if op == "is_false":
        return not _truthy(left)
    if op == "equals":
        return _same(left, right)
    if op == "not_equals":
        return not _same(left, right)
    if op in ("contains", "not_contains"):
        if isinstance(left, list):
            found = any(_same(x, right) for x in left)
        elif isinstance(left, dict):
            found = str(right) in left
        else:
            found = str(right).lower() in ("" if left is None else str(left)).lower()
        return found if op == "contains" else not found
    na, nb = _number(left), _number(right)
    if na is None or nb is None:
        return False
    return {"greater_than": na > nb, "less_than": na < nb, "at_least": na >= nb, "at_most": na <= nb}[op]
