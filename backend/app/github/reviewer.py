"""
github/reviewer.py
==================
Runs pull request reviews in the background and posts the result to GitHub.

Lifecycle of a pr_reviews row:
    queued -> running -> completed | failed
    queued/running -> superseded   (a newer push arrived; that push gets its own review)
    queued/running -> cancelled    (the PR was closed)
    skipped                        (draft, fork PR from an outsider, hourly limit, nothing to review)

Reviews run in a small thread pool inside the API process, like the web
reviews. If the server restarts, reviews that were running are marked failed
and queued ones are started again (see recover()).
"""

import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Optional

from sqlalchemy import func, insert, select, update

from app.core import llm_routing
from app.code_review_agent.runner import stream_review
from app.core.db import transaction
from app.core.schema import audit_events, pr_reviews
from app.github.client import GitHubError, InstallationClient
from app.github.diff import build_review_input, locate
from app.notifications import service as notifications

logger = logging.getLogger(__name__)

MAX_WORKERS = 2
INLINE_SEVERITIES = ("critical", "high")
MAX_INLINE_COMMENTS = 20
MAX_BODY_CHARS = 60_000           # GitHub's limit is 65,536
SEVERITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3}
MARKER = "<!-- prodsuite-code-review -->"

_executor = ThreadPoolExecutor(max_workers=MAX_WORKERS, thread_name_prefix="pr-review")
_running: Dict[str, threading.Event] = {}     # review id -> cancel flag
_running_lock = threading.Lock()


# ---------------------------------------------------------------------------
# Queue control
# ---------------------------------------------------------------------------

def submit(review_id: str) -> None:
    with _running_lock:
        _running.setdefault(review_id, threading.Event())
    _executor.submit(_run_safely, review_id)


def stop_reviews(repo: str, pr_number: int, status: str, keep: Optional[str] = None) -> int:
    """Mark the PR's queued and running reviews as superseded or cancelled and stop them."""
    with transaction() as conn:
        q = (update(pr_reviews)
             .where(pr_reviews.c.repo == repo, pr_reviews.c.pr_number == pr_number,
                    pr_reviews.c.status.in_(("queued", "running")))
             .values(status=status, finished_at=func.now())
             .returning(pr_reviews.c.id))
        if keep:
            q = q.where(pr_reviews.c.id != keep)
        ids = [str(r) for r in conn.execute(q).scalars()]
    with _running_lock:
        for rid in ids:
            if rid in _running:
                _running[rid].set()
    return len(ids)


def recover() -> None:
    """At startup: fail reviews interrupted by a restart, restart queued ones."""
    with transaction() as conn:
        failed = conn.execute(
            update(pr_reviews).where(pr_reviews.c.status == "running")
            .values(status="failed", error="The server restarted during this review.", finished_at=func.now())
            .returning(pr_reviews.c.id)).all()
        queued = conn.execute(select(pr_reviews.c.id).where(pr_reviews.c.status == "queued")).scalars().all()
    if failed or queued:
        logger.info("PR reviews after restart: %d marked failed, %d restarted", len(failed), len(queued))
    for rid in queued:
        submit(str(rid))


# ---------------------------------------------------------------------------
# One review
# ---------------------------------------------------------------------------

def _set(review_id: str, only_if: Optional[tuple] = None, **values) -> bool:
    """Update the row; with only_if, only while its status is one of those. Returns True if updated."""
    with transaction() as conn:
        q = update(pr_reviews).where(pr_reviews.c.id == review_id)
        if only_if:
            q = q.where(pr_reviews.c.status.in_(only_if))
        return conn.execute(q.values(**values)).rowcount > 0


def _run_safely(review_id: str) -> None:
    try:
        run_review(review_id)
    except Exception as exc:   # never let a review take the worker thread down
        logger.exception("PR review %s failed", review_id)
        _set(review_id, only_if=("queued", "running"), status="failed",
             error=str(exc)[:500], finished_at=func.now())
    finally:
        with _running_lock:
            _running.pop(review_id, None)


def run_review(review_id: str) -> None:
    with _running_lock:
        cancel = _running.setdefault(review_id, threading.Event())
    with transaction() as conn:
        row = conn.execute(select(pr_reviews).where(pr_reviews.c.id == review_id)).mappings().first()
    if row is None or not _set(review_id, only_if=("queued",), status="running", started_at=func.now()):
        return  # superseded or cancelled before it started

    repo, number, sha = row["repo"], row["pr_number"], row["head_sha"]
    gh = InstallationClient(row["installation_id"])

    pr = gh.get_pull(repo, number)
    if pr.get("state") != "open":
        _set(review_id, only_if=("running",), status="cancelled", error="The pull request was closed.",
             finished_at=func.now())
        return
    if pr["head"]["sha"] != sha:
        _set(review_id, only_if=("running",), status="superseded", finished_at=func.now())
        return

    review_input = build_review_input(gh.list_pull_files(repo, number))
    if not review_input.files:
        _set(review_id, only_if=("running",), status="skipped", files_reviewed=0, finished_at=func.now(),
             error="No reviewable changes (only removed, binary, generated or very large files).")
        return

    # The PR's workspace's model and key (Settings -> AI models); a workspace with none fails the
    # review with the reason, which the GitHub page shows
    with llm_routing.scope(str(row["workspace_id"]), "code-reviewer"):
        result = _review(review_input.text, f"{repo}#{number}", cancel)
    if cancel.is_set() or result is None:
        return  # superseded, cancelled, or the row was already updated

    findings: List[Dict[str, Any]] = sorted(result.get("findings", []),
                                            key=lambda f: SEVERITY_ORDER.get(f.get("severity"), 9))
    fixes = {fx["finding_id"]: fx for fx in result.get("fixes", [])}
    comments = _inline_comments(findings, fixes, review_input.files)
    body = _summary(result, findings, review_input, sha, inline=len(comments))

    # A newer push may have arrived while the model was working
    with transaction() as conn:
        status = conn.execute(select(pr_reviews.c.status).where(pr_reviews.c.id == review_id)).scalar_one()
    if status != "running":
        return

    try:
        posted = gh.create_review(repo, number, sha, body, comments)
    except GitHubError as exc:
        if exc.status != 422 or not comments:
            raise
        # 422 usually means a comment points at a line GitHub won't accept; post the summary alone
        logger.warning("GitHub rejected inline comments on %s#%d (%s); posting summary only", repo, number, exc)
        comments = []
        posted = gh.create_review(repo, number, sha, _summary(result, findings, review_input, sha, inline=0), [])

    with transaction() as conn:
        conn.execute(update(pr_reviews).where(pr_reviews.c.id == review_id, pr_reviews.c.status == "running").values(
            status="completed", health_score=result.get("health_score"), findings=findings,
            files_reviewed=len(review_input.files), inline_comments=len(comments),
            github_review_url=posted.get("html_url"), finished_at=func.now()))
        conn.execute(insert(audit_events).values(
            workspace_id=row["workspace_id"], user_id=None, action="github.pr_review", resource_type="pr_review",
            resource_id=review_id, details={"repo": repo, "pr": number, "findings": len(findings),
                                            "inline_comments": len(comments)}))
    logger.info("Posted review on %s#%d: %d findings, %d inline", repo, number, len(findings), len(comments))
    notifications.pr_review_posted(str(row["workspace_id"]), repo, number, row["pr_title"],
                                   result.get("health_score"), findings, posted.get("html_url"), row["pr_url"])


def _review(diff: str, name: str, cancel: threading.Event) -> Optional[Dict[str, Any]]:
    """Run the review graph; returns the 'complete' data, or raises with the reason."""
    for update_ in stream_review(diff, repo_name=name, cancel=cancel):
        if update_.get("status") == "complete":
            return update_["data"]
        if update_.get("status") == "error":
            raise RuntimeError(update_.get("message", "Review failed."))
    return None  # cancelled


# ---------------------------------------------------------------------------
# Formatting for GitHub
# ---------------------------------------------------------------------------

def _cell(text: str) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ").strip()


def _inline_comments(findings, fixes, files) -> List[Dict[str, Any]]:
    comments = []
    for f in findings:
        if f.get("severity") not in INLINE_SEVERITIES or len(comments) >= MAX_INLINE_COMMENTS:
            continue
        fix = fixes.get(f.get("id"))
        anchor = locate(f.get("line_ref", ""), fix.get("original_code") if fix else None, files)
        if anchor is None:
            continue
        body = f"**{f['severity'].upper()} · {f.get('agent', 'review')}**\n\n{f['description']}"
        if fix and anchor.exact:
            body += f"\n\n```suggestion\n{fix['suggested_code'].rstrip()}\n```"
        comment = {"path": anchor.path, "line": anchor.end, "side": "RIGHT", "body": body}
        if anchor.start != anchor.end:
            comment.update(start_line=anchor.start, start_side="RIGHT")
        f["inline"] = True
        comments.append(comment)
    return comments


def _summary(result, findings, review_input, sha: str, inline: int) -> str:
    counts: Dict[str, int] = {}
    for f in findings:
        counts[f.get("severity", "medium")] = counts.get(f.get("severity", "medium"), 0) + 1
    breakdown = ", ".join(f"{counts[s]} {s}" for s in SEVERITY_ORDER if counts.get(s))
    score = result.get("health_score")

    lines = [MARKER, "## ProdSuite code review", ""]
    lines.append(f"**Health score: {score}/100** · {len(findings)} finding{'s' if len(findings) != 1 else ''}"
                 + (f" ({breakdown})" if breakdown else "") + f" · {len(review_input.files)} files reviewed")
    if result.get("explanation"):
        lines += ["", str(result["explanation"]).strip()]
    if findings:
        lines += ["", "| Severity | Area | Where | Finding |", "|---|---|---|---|"]
        for f in findings:
            where = _cell(f.get("line_ref", "")) or "—"
            lines.append(f"| {f.get('severity', '')} | {f.get('agent', '')} | `{where}` | {_cell(f.get('description', ''))} |")
    else:
        lines += ["", "No issues found in the changed code."]

    skipped = {k: v for k, v in review_input.skipped.items() if v}
    if skipped:
        labels = {"removed": "removed", "binary_or_too_large": "binary or too large", "generated": "generated",
                  "over_total_limit": "over the size limit"}
        lines += ["", "Not reviewed: " + ", ".join(f"{n} {labels[k]}" for k, n in skipped.items()) + "."]
    note = f"Inline comments on {inline} critical or high finding{'s' if inline != 1 else ''}." if inline else \
        "Inline comments are added for critical and high findings when their line can be confirmed."
    lines += ["", f"<sub>Reviewed commit {sha[:7]}. {note}</sub>"]

    body = "\n".join(lines)
    if len(body) > MAX_BODY_CHARS:
        body = body[:MAX_BODY_CHARS] + "\n\n…(truncated)"
    return body
