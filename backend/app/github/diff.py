"""
github/diff.py
==============
Turn a pull request's changed files into review input, and map findings back
to lines GitHub will accept for inline comments.

GitHub only allows a review comment on a line that appears in the diff (an
added or unchanged context line, on the new side). The model's own line
numbers are often a little off, so a finding gets an inline comment only when
its line can be confirmed:
  1. its fix quotes code that matches consecutive lines of the diff exactly
     (that also gives the range for a ```suggestion block), or
  2. its line_ref names a file and line that are in the diff.
Anything else stays in the summary only.
"""

import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from app.services.git_fetcher import GENERATED_NAME_PATTERNS

MAX_PATCH_BYTES = 50_000      # same limits as repo reviews
MAX_TOTAL_BYTES = 150_000

_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")
_LINE_REF = re.compile(r"(?:^|[:#\s])L?(\d+)(?:\s*[-–]\s*L?\d+)?\s*$")


@dataclass
class ChangedFile:
    path: str
    lines: Dict[int, str] = field(default_factory=dict)   # new-side line number -> text, for '+' and ' ' lines


@dataclass
class ReviewInput:
    text: str                                    # unified diff given to the reviewer
    files: Dict[str, ChangedFile]
    skipped: Dict[str, int]                      # reason -> count


def parse_patch(patch: str) -> Dict[int, str]:
    """New-side line numbers of the added and context lines in a GitHub file patch."""
    lines: Dict[int, str] = {}
    n = None
    for raw in patch.splitlines():
        m = _HUNK.match(raw)
        if m:
            n = int(m.group(1))
            continue
        if n is None or raw.startswith("\\"):      # "\ No newline at end of file"
            continue
        if raw.startswith("-"):
            continue
        lines[n] = raw[1:] if raw[:1] in "+ " else raw
        n += 1
    return lines


def build_review_input(pr_files: List[dict]) -> ReviewInput:
    """Unified diff of the reviewable files, within the size limits."""
    parts: List[str] = []
    files: Dict[str, ChangedFile] = {}
    skipped = {"removed": 0, "binary_or_too_large": 0, "generated": 0, "over_total_limit": 0}
    total = 0
    for f in pr_files:
        path = f.get("filename", "")
        patch = f.get("patch")
        if f.get("status") == "removed":
            skipped["removed"] += 1
            continue
        if not patch or len(patch.encode()) > MAX_PATCH_BYTES:
            # GitHub leaves out the patch for binary and very large files
            skipped["binary_or_too_large"] += 1
            continue
        if GENERATED_NAME_PATTERNS.search(path):
            skipped["generated"] += 1
            continue
        size = len(patch.encode())
        if total + size > MAX_TOTAL_BYTES:
            skipped["over_total_limit"] += 1
            continue
        total += size
        old = f.get("previous_filename") or path
        parts.append(f"diff --git a/{old} b/{path}\n--- a/{old}\n+++ b/{path}\n{patch}\n")
        files[path] = ChangedFile(path=path, lines=parse_patch(patch))
    return ReviewInput(text="".join(parts), files=files, skipped=skipped)


def _match_path(ref_path: str, files: Dict[str, ChangedFile]) -> Optional[str]:
    ref_path = ref_path.strip().lstrip("./").removeprefix("b/").removeprefix("a/")
    if not ref_path:
        return None
    if ref_path in files:
        return ref_path
    candidates = [p for p in files if p.endswith("/" + ref_path) or ref_path.endswith("/" + p)]
    return candidates[0] if len(candidates) == 1 else None


def _norm(line: str) -> str:
    return line.strip()


def _strip_markers(code: str) -> List[str]:
    out = []
    for line in code.splitlines():
        if line[:1] in "+-" and not line.startswith(("+++", "---")):
            line = line[1:]
        if line.strip():
            out.append(_norm(line))
    return out


def _find_block(quoted: List[str], changed: ChangedFile) -> Optional[Tuple[int, int]]:
    """First run of consecutive diff lines equal to the quoted lines (blank lines ignored)."""
    if not quoted:
        return None
    numbers = sorted(n for n, text in changed.lines.items() if text.strip())
    for i in range(len(numbers) - len(quoted) + 1):
        window = numbers[i:i + len(quoted)]
        if all(_norm(changed.lines[n]) == q for n, q in zip(window, quoted)):
            start, end = window[0], window[-1]
            # Every line in the range must be in the diff, or GitHub rejects the comment
            if all(n in changed.lines for n in range(start, end + 1)):
                return start, end
    return None


@dataclass
class Anchor:
    path: str
    start: int
    end: int
    exact: bool          # True when found from the quoted code, so a suggestion can replace the range


def locate(line_ref: str, original_code: Optional[str], files: Dict[str, ChangedFile]) -> Optional[Anchor]:
    ref = line_ref or ""
    ref_path = ref.rsplit(":", 1)[0] if ":" in ref else ref
    path = _match_path(ref_path, files)

    if original_code:
        quoted = _strip_markers(original_code)
        # Look in the named file first, then anywhere (the model sometimes names the file loosely)
        for candidate in ([path] if path else []) + [p for p in files if p != path]:
            block = _find_block(quoted, files[candidate])
            if block:
                return Anchor(candidate, block[0], block[1], exact=True)

    if path:
        m = _LINE_REF.search(ref)
        if m and int(m.group(1)) in files[path].lines:
            n = int(m.group(1))
            return Anchor(path, n, n, exact=False)
    return None
