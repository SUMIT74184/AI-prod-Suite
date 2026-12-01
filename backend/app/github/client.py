"""
github/client.py
================
Small GitHub REST client for the GitHub App.

Two kinds of credentials:
  - App credentials (app id + private key) sign a short JWT, which is
    exchanged for an installation token (valid 1 hour, cached here). That
    token reads pull requests and posts reviews on the installation's repos.
  - OAuth (client id + secret) turns the `code` from GitHub's redirect into a
    user token, used only to check which installations that GitHub user really
    has before linking them to a workspace. The token is not stored.
"""

import hashlib
import hmac
import logging
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

import httpx
import jwt

from app import config

logger = logging.getLogger(__name__)

API = "https://api.github.com"
HEADERS = {
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
    "User-Agent": "prodsuite-code-reviewer",
}
TIMEOUT = httpx.Timeout(20.0, connect=10.0)
MAX_FILE_PAGES = 30              # 100 files per page; GitHub lists at most 3,000 files per PR


class GitHubNotConfigured(RuntimeError):
    pass


class GitHubError(RuntimeError):
    def __init__(self, message: str, status: Optional[int] = None):
        super().__init__(message)
        self.status = status


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

def _private_key() -> str:
    if config.GITHUB_APP_PRIVATE_KEY:
        return config.GITHUB_APP_PRIVATE_KEY
    if config.GITHUB_APP_PRIVATE_KEY_PATH:
        with open(config.GITHUB_APP_PRIVATE_KEY_PATH) as f:
            return f.read()
    raise GitHubNotConfigured("GITHUB_APP_PRIVATE_KEY_PATH is not set")


def app_configured() -> bool:
    return bool(config.GITHUB_APP_ID and config.GITHUB_WEBHOOK_SECRET and config.GITHUB_APP_SLUG
                and (config.GITHUB_APP_PRIVATE_KEY or config.GITHUB_APP_PRIVATE_KEY_PATH))


def oauth_configured() -> bool:
    return bool(config.GITHUB_CLIENT_ID and config.GITHUB_CLIENT_SECRET)


def verify_webhook_signature(body: bytes, signature_header: Optional[str]) -> bool:
    """Check X-Hub-Signature-256 (HMAC-SHA256 of the raw body with the webhook secret)."""
    if not config.GITHUB_WEBHOOK_SECRET or not signature_header or not signature_header.startswith("sha256="):
        return False
    expected = hmac.new(config.GITHUB_WEBHOOK_SECRET.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature_header[len("sha256="):])


# ---------------------------------------------------------------------------
# App and installation tokens
# ---------------------------------------------------------------------------

def _app_jwt() -> str:
    if not config.GITHUB_APP_ID:
        raise GitHubNotConfigured("GITHUB_APP_ID is not set")
    now = int(time.time())
    # iat 60 s in the past allows for clock drift; GitHub allows at most 10 minutes
    return jwt.encode({"iat": now - 60, "exp": now + 540, "iss": config.GITHUB_APP_ID}, _private_key(), algorithm="RS256")


_tokens: Dict[int, Tuple[str, float]] = {}
_tokens_lock = threading.Lock()


def installation_token(installation_id: int) -> str:
    with _tokens_lock:
        cached = _tokens.get(installation_id)
        if cached and cached[1] - time.time() > 300:
            return cached[0]
    res = httpx.post(f"{API}/app/installations/{installation_id}/access_tokens",
                     headers={**HEADERS, "Authorization": f"Bearer {_app_jwt()}"}, timeout=TIMEOUT)
    _raise_for(res, "get an installation token")
    data = res.json()
    # expires_at is ISO 8601; tokens last an hour, so cache for 55 minutes to be safe
    token = data["token"]
    with _tokens_lock:
        _tokens[installation_id] = (token, time.time() + 55 * 60)
    return token


def _raise_for(res: httpx.Response, doing: str) -> None:
    if res.is_success:
        return
    try:
        message = res.json().get("message", "")
    except ValueError:
        message = res.text[:200]
    raise GitHubError(f"GitHub refused to {doing} ({res.status_code}): {message}", res.status_code)


class InstallationClient:
    """API calls made as one installation of the app."""

    def __init__(self, installation_id: int):
        self.installation_id = installation_id

    def _headers(self, accept: Optional[str] = None) -> Dict[str, str]:
        h = {**HEADERS, "Authorization": f"Bearer {installation_token(self.installation_id)}"}
        if accept:
            h["Accept"] = accept
        return h

    def get_pull(self, repo: str, number: int) -> Dict[str, Any]:
        res = httpx.get(f"{API}/repos/{repo}/pulls/{number}", headers=self._headers(), timeout=TIMEOUT)
        _raise_for(res, f"read pull request {repo}#{number}")
        return res.json()

    def list_pull_files(self, repo: str, number: int) -> List[Dict[str, Any]]:
        files: List[Dict[str, Any]] = []
        for page in range(1, MAX_FILE_PAGES + 1):
            res = httpx.get(f"{API}/repos/{repo}/pulls/{number}/files",
                            params={"per_page": 100, "page": page}, headers=self._headers(), timeout=TIMEOUT)
            _raise_for(res, f"list files of {repo}#{number}")
            batch = res.json()
            files.extend(batch)
            if len(batch) < 100:
                break
        return files

    def create_review(self, repo: str, number: int, commit_id: str, body: str,
                      comments: List[Dict[str, Any]]) -> Dict[str, Any]:
        payload = {"commit_id": commit_id, "event": "COMMENT", "body": body, "comments": comments}
        res = httpx.post(f"{API}/repos/{repo}/pulls/{number}/reviews", json=payload,
                         headers=self._headers(), timeout=TIMEOUT)
        _raise_for(res, f"post a review on {repo}#{number}")
        return res.json()


# ---------------------------------------------------------------------------
# OAuth: prove which installations a GitHub user has
# ---------------------------------------------------------------------------

def exchange_oauth_code(code: str) -> str:
    """Turn the `code` from GitHub's redirect into a user access token."""
    if not oauth_configured():
        raise GitHubNotConfigured("GITHUB_CLIENT_ID and GITHUB_CLIENT_SECRET are not set")
    res = httpx.post("https://github.com/login/oauth/access_token",
                     params={"client_id": config.GITHUB_CLIENT_ID, "client_secret": config.GITHUB_CLIENT_SECRET,
                             "code": code},
                     headers={"Accept": "application/json", "User-Agent": HEADERS["User-Agent"]}, timeout=TIMEOUT)
    _raise_for(res, "exchange the authorization code")
    data = res.json()
    if "access_token" not in data:
        # GitHub answers 200 with {"error": "bad_verification_code", ...} for used or expired codes
        raise GitHubError(f"GitHub did not accept the authorization code: {data.get('error_description') or data.get('error')}")
    return data["access_token"]


def user_installations(user_token: str) -> List[Dict[str, Any]]:
    """Installations of this app that the GitHub user can access."""
    installations: List[Dict[str, Any]] = []
    headers = {**HEADERS, "Authorization": f"Bearer {user_token}"}
    for page in range(1, 11):
        res = httpx.get(f"{API}/user/installations", params={"per_page": 100, "page": page},
                        headers=headers, timeout=TIMEOUT)
        _raise_for(res, "list your installations")
        batch = res.json().get("installations", [])
        installations.extend(batch)
        if len(batch) < 100:
            break
    return installations
