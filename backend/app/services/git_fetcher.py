import os
import re
import stat
import time
import base64
import shutil
import signal
import tempfile
import threading
import subprocess
import logging
from urllib.parse import urlsplit
from typing import List, Dict, Tuple, Optional

from app.config import REPO_REVIEW_HOSTS

logger = logging.getLogger(__name__)

# List of extensions we want to scan (ignore images, binaries, etc.)
SUPPORTED_EXTENSIONS = {
    ".py", ".js", ".ts", ".jsx", ".tsx", ".java", ".c", ".cpp", 
    ".h", ".hpp", ".go", ".rs", ".rb", ".php", ".cs"
}

# Directories to always skip
IGNORE_DIRS = {
    ".git", "node_modules", "venv", ".venv", "env", "__pycache__", 
    "dist", "build", "out", "target", "vendor",
    ".next", ".nuxt", "coverage", "site-packages", "__generated__", "generated"
}

CLONE_TIMEOUT_S = 60


class CloneCancelled(Exception):
    """The browser disconnected while the repository was being cloned."""


class CloneTimeout(Exception):
    """git clone took longer than CLONE_TIMEOUT_S."""


def _kill_clone(proc: subprocess.Popen) -> None:
    """Kill git and the helpers it started (e.g. git-remote-https)."""
    try:
        if hasattr(os, "killpg"):
            os.killpg(proc.pid, signal.SIGKILL)
        else:
            proc.kill()
    except ProcessLookupError:
        pass
    proc.wait()


_PATH_PART = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._-]*$")


def validate_repo_url(url: str) -> str:
    """Return a clean https clone URL, or raise ValueError with a message for the user.

    Only https URLs on REPO_REVIEW_HOSTS with an owner/repo path are accepted, so a
    value can't make git read local files (file://), reach internal hosts, use
    another transport, or be read as a command-line option.
    """
    url = (url or "").strip()
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        raise ValueError("That is not a valid repository URL.")
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or not host:
        raise ValueError("Use an https:// repository URL, e.g. https://github.com/owner/repo.")
    if host not in REPO_REVIEW_HOSTS:
        raise ValueError(f"Repositories can only be reviewed from: {', '.join(sorted(REPO_REVIEW_HOSTS))}.")
    if parts.username or parts.password or port not in (None, 443) or parts.query or parts.fragment:
        raise ValueError("Use a plain repository URL, without a username, port, query or #fragment. "
                         "Put an access token in the token field instead.")
    segments = [s for s in parts.path.split("/") if s]
    if len(segments) < 2 or not all(_PATH_PART.match(s) for s in segments):
        raise ValueError("The URL must point to a repository, e.g. https://github.com/owner/repo.")
    return f"https://{host}/{'/'.join(segments)}"


# Basic-auth user name each host expects alongside an access token
_TOKEN_USERS = {"github.com": "x-access-token", "gitlab.com": "oauth2", "bitbucket.org": "x-token-auth"}


def _git_env(clone_url: str, token: Optional[str]) -> Dict[str, str]:
    """Environment for git: no prompts, no LFS downloads, and the token (if any) as a header.

    The token goes in GIT_CONFIG_* variables, not the URL, so it is not in the
    process command line (visible to every user through ps) or in the clone's
    .git/config. The header is scoped to the repository's host, so a redirect to
    another host never receives it.
    """
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_LFS_SKIP_SMUDGE="1")
    if token:
        host = urlsplit(clone_url).hostname
        basic = base64.b64encode(f"{_TOKEN_USERS.get(host, 'oauth2')}:{token}".encode()).decode()
        env.update(
            GIT_CONFIG_COUNT="1",
            GIT_CONFIG_KEY_0=f"http.https://{host}/.extraHeader",
            GIT_CONFIG_VALUE_0=f"Authorization: Basic {basic}",
        )
    return env


def _clone_command(clone_url: str, dest: str) -> List[str]:
    return [
        "git",
        "-c", "core.symlinks=false",        # check symlinks out as plain text files
        "-c", "protocol.allow=never",       # no transport but https, even via redirects or submodules
        "-c", "protocol.https.allow=always",
        "clone", "--depth", "1", "--no-tags",
        "--",                               # nothing after this is read as an option
        clone_url, dest,
    ]


def _safe_regular_file(path: str, root: str) -> bool:
    """True only for a regular file (not a symlink, FIFO or device) inside `root`."""
    try:
        if not stat.S_ISREG(os.lstat(path).st_mode):
            return False
    except OSError:
        return False
    real_root = os.path.realpath(root)
    return os.path.commonpath([real_root, os.path.realpath(path)]) == real_root


def _run_clone(cmd: List[str], cancel: Optional[threading.Event], timeout: float,
               env: Optional[Dict[str, str]] = None) -> int:
    """Run git clone, stopping it on cancel or after `timeout` seconds. Returns the exit code."""
    if env is None:
        env = dict(os.environ, GIT_TERMINAL_PROMPT="0")  # never wait for a password prompt
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,  # stderr can contain the token-bearing URL
        env=env,
        start_new_session=True,     # own process group, so _kill_clone reaches the helpers
    )
    deadline = time.monotonic() + timeout
    while True:
        try:
            return proc.wait(timeout=0.5)
        except subprocess.TimeoutExpired:
            pass
        if cancel is not None and cancel.is_set():
            _kill_clone(proc)
            raise CloneCancelled()
        if time.monotonic() > deadline:
            _kill_clone(proc)
            raise CloneTimeout(
                f"Cloning the repository took longer than {timeout:g} s. "
                "The repository may be too large, or the host may be slow or unreachable."
            )


# Limits on how much code goes into the review prompt. A smaller prompt means
# faster replies and fewer timeouts.
MAX_FILES_TO_SCAN = 20
MAX_FILE_BYTES = 50_000       # skip any single file larger than this
MAX_TOTAL_BYTES = 150_000     # stop adding files once the prompt would pass this

# File names that are almost always machine-generated
GENERATED_NAME_PATTERNS = re.compile(
    r"(\.min\.(js|ts)$|\.bundle\.js$|\.chunk\.js$|\.d\.ts$|_pb2(_grpc)?\.py$|\.pb\.go$|"
    r"\.pb\.(h|cc)$|\.g\.(cs|dart)$|\.generated\.\w+$|\.designer\.cs$)",
    re.IGNORECASE,
)
# Header markers that code generators write at the top of a file
GENERATED_HEADER = re.compile(r"@generated|do not edit|auto-?generated|generated by", re.IGNORECASE)
MINIFIED_LINE_LENGTH = 1_000  # an average line this long means minified code


def _is_generated(rel_path: str, content: str) -> bool:
    if GENERATED_NAME_PATTERNS.search(rel_path):
        return True
    if GENERATED_HEADER.search("\n".join(content.splitlines()[:5])):
        return True
    lines = content.count("\n") + 1
    return len(content) / lines > MINIFIED_LINE_LENGTH

class GitFetcher:
    """
    Utility to clone a GitHub/GitLab repository and extract source code files.
    """

    @staticmethod
    def clone_and_extract(repo_url: str, token: str | None = None,
                          cancel: Optional[threading.Event] = None,
                          timeout: float = CLONE_TIMEOUT_S) -> Tuple[List[Dict[str, str]], Dict[str, int]]:
        """
        Shallow clones a repository, reads its important files, and returns them.

        Files are taken in priority order until MAX_FILES_TO_SCAN files or
        MAX_TOTAL_BYTES are reached. Generated files and files larger than
        MAX_FILE_BYTES are skipped.

        Args:
            repo_url: The URL of the repository.
            token: Optional Personal Access Token for private repos.
            cancel: If set while cloning (the browser left), the clone is killed.
            timeout: Seconds before the clone is killed.

        Raises:
            ValueError (URL not allowed), CloneCancelled, CloneTimeout

        Returns:
            (files, skipped): files is [{"filepath": "src/main.py", "content": "..."}];
            skipped counts the files left out, by reason.
        """
        clone_url = validate_repo_url(repo_url)

        temp_dir = tempfile.mkdtemp(prefix="lumina_repo_")
        extracted_files = []
        skipped = {"generated": 0, "too_large": 0, "over_total_limit": 0, "over_file_count": 0, "symlink": 0}

        try:
            logger.info("Cloning repository into %s", temp_dir)

            # Shallow clone to save time and bandwidth
            returncode = _run_clone(_clone_command(clone_url, temp_dir), cancel, timeout,
                                    env=_git_env(clone_url, token))

            if returncode != 0:
                logger.error("Git clone failed.")
                raise Exception("Failed to clone repository. Check URL and access permissions.")

            logger.info("Clone successful. Scanning files...")

            # Collect candidate paths first; only read the ones that fit
            candidates = []
            for root, dirs, files in os.walk(temp_dir):
                # Prune ignored directories
                dirs[:] = [d for d in dirs if d not in IGNORE_DIRS]

                for file in files:
                    ext = os.path.splitext(file)[1].lower()
                    if ext in SUPPORTED_EXTENSIONS:
                        filepath = os.path.join(root, file)
                        # Never follow a link out of the clone (e.g. to the server's .env)
                        if not _safe_regular_file(filepath, temp_dir):
                            skipped["symlink"] += 1
                            continue
                        candidates.append((filepath, os.path.relpath(filepath, temp_dir)))

            # Sort files roughly by importance (e.g., prioritize src/, main, index)
            candidates.sort(key=lambda c: (
                0 if "src" in c[1] or "main" in c[1] else 1,
                len(c[1])
            ))

            total_bytes = 0
            for filepath, rel_path in candidates:
                if len(extracted_files) >= MAX_FILES_TO_SCAN:
                    skipped["over_file_count"] += 1
                    continue
                if GENERATED_NAME_PATTERNS.search(rel_path):
                    skipped["generated"] += 1
                    continue
                size = os.lstat(filepath).st_size
                if size > MAX_FILE_BYTES:
                    skipped["too_large"] += 1
                    continue
                if total_bytes + size > MAX_TOTAL_BYTES:
                    # A smaller file further down the list may still fit
                    skipped["over_total_limit"] += 1
                    continue

                try:
                    # O_NOFOLLOW: refuse a symlink even if one appeared after the check above
                    fd = os.open(filepath, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
                    with open(fd, "r", encoding="utf-8") as f:
                        content = f.read()
                except Exception as e:
                    logger.warning("Could not read file %s: %s", rel_path, e)
                    continue

                if not content.strip():  # Skip empty files
                    continue
                if _is_generated(rel_path, content):
                    skipped["generated"] += 1
                    continue

                extracted_files.append({"filepath": rel_path, "content": content})
                total_bytes += size

            logger.info("Extracted %d files (%d bytes) for analysis. Skipped: %s",
                        len(extracted_files), total_bytes, skipped)

            return extracted_files, skipped

        finally:
            # Clean up temp directory
            shutil.rmtree(temp_dir, ignore_errors=True)
