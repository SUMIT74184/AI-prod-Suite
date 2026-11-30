"""
code_review_agent/json_parsing.py
=================================
Tolerant JSON extraction for LLM replies.

Models wrap JSON in fences, add prose before or after it (sometimes with
braces in it), leave trailing commas, or get cut off mid-reply. These helpers
find the object we asked for instead of giving up on the whole reply.
"""

import json
import re
from typing import Callable, Iterator, List, Tuple

_decoder = json.JSONDecoder()
_TRAILING_COMMA = re.compile(r",\s*([}\]])")


def _objects(text: str) -> Iterator[dict]:
    """Yield every JSON object that parses, trying each '{' as a start."""
    i = text.find("{")
    while i != -1:
        try:
            obj, end = _decoder.raw_decode(text, i)
        except json.JSONDecodeError:
            i = text.find("{", i + 1)
            continue
        if isinstance(obj, dict):
            yield obj
        i = text.find("{", end)


def extract_object(text: str, is_wanted: Callable[[dict], bool]) -> dict:
    """Return the first object in the reply that is_wanted accepts.

    Tries the reply as-is, then with trailing commas removed. Raises ValueError if nothing fits.
    """
    for candidate in (text, _TRAILING_COMMA.sub(r"\1", text)):
        for obj in _objects(candidate):
            if is_wanted(obj):
                return obj
    raise ValueError("no usable JSON object in model reply")


def salvage_list(text: str, key: str) -> Tuple[List[dict], bool]:
    """Recover the complete objects from a list in a reply that was cut off.

    For '{"findings": [{...}, {...}, {"agent": "qu' this returns the first two
    objects. The bool says whether the list's closing ']' was reached, i.e.
    whether the list itself is complete even though the reply is not.
    """
    match = re.search(r'"%s"\s*:\s*\[' % re.escape(key), text)
    if not match:
        return [], False
    items, i = [], match.end()
    while True:
        while i < len(text) and text[i] in " \t\r\n,":
            i += 1
        if i < len(text) and text[i] == "]":
            return items, True
        try:
            obj, i = _decoder.raw_decode(text, i)
        except json.JSONDecodeError:
            return items, False
        if isinstance(obj, dict):
            items.append(obj)


def parse_list_reply(text: str, key: str) -> Tuple[dict, bool]:
    """Parse a reply whose main content is a list under `key`.

    Returns (parsed, complete). complete is False when only part of the list
    could be recovered from a cut-off reply. Raises ValueError if nothing usable is found.
    """
    try:
        return extract_object(text, lambda o: isinstance(o.get(key), list)), True
    except ValueError:
        items, closed = salvage_list(text, key)
        if items or closed:
            return {key: items}, closed
        raise
