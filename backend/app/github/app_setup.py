"""
github/app_setup.py
===================
Create the GitHub App from inside the product instead of by hand.

GitHub's "app manifest" flow:
  1. We build a manifest (name, permissions, webhook URL, redirect URLs) and
     the admin's browser POSTs it to github.com/settings/apps/new.
  2. The admin clicks "Create GitHub App" on GitHub. GitHub redirects back
     with a one-time `code` (valid for an hour).
  3. We exchange the code at POST /app-manifests/{code}/conversions and get
     the app id, slug, OAuth client id/secret, webhook secret and private key.

Those credentials are stored in github_app_config, encrypted with
SECRETS_ENCRYPTION_KEY, and copied into app.config so the rest of the GitHub
code (which reads config.GITHUB_*) works without a restart.

GITHUB_* environment variables still win: if GITHUB_APP_ID is set in the
environment, the stored row is ignored and setup from the app is refused.
"""

import json
import logging
import re
import threading
import time
from typing import Any, Dict, Optional
from urllib.parse import urlsplit

import httpx
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app import config
from app.core import crypto
from app.core.db import transaction
from app.core.schema import github_app_config
from app.github.client import API, HEADERS, TIMEOUT, GitHubError

logger = logging.getLogger(__name__)

_ENV_APP_ID = config.GITHUB_APP_ID          # captured at import, before anything below sets config
_FIELDS = ("GITHUB_APP_ID", "GITHUB_APP_SLUG", "GITHUB_APP_PRIVATE_KEY", "GITHUB_WEBHOOK_SECRET",
           "GITHUB_CLIENT_ID", "GITHUB_CLIENT_SECRET")

_ORG = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$")
MAX_NAME = 34                              # GitHub's limit for app names
_lock = threading.Lock()
_loaded: Dict[str, Any] = {"source": "env" if _ENV_APP_ID else None, "row": None, "checked": 0.0}
RELOAD_EVERY_S = 10


class SetupError(ValueError):
    """A problem the admin can fix; the message is shown to them."""


# ---------------------------------------------------------------------------
# Loading stored credentials into app.config
# ---------------------------------------------------------------------------

def source() -> Optional[str]:
    """'env' (GITHUB_* variables), 'app' (created from the app), or None (not set up)."""
    return _loaded["source"]


def stored_info() -> Optional[Dict[str, Any]]:
    """Non-secret details of the app created from the app, if any."""
    row = _loaded["row"]
    if not row:
        return None
    return {"app_id": row["app_id"], "slug": row["slug"], "owner": row["owner_login"],
            "html_url": row["html_url"], "webhook_url": row["webhook_url"]}


def load(force: bool = False) -> None:
    """Copy stored credentials into app.config (unless env vars configure the app).
    Without force, re-reads the database at most every RELOAD_EVERY_S seconds, so a
    second worker process picks up an app created through the first one."""
    if _ENV_APP_ID:
        return
    with _lock:
        if not force and time.time() - _loaded["checked"] < RELOAD_EVERY_S:
            return
        _loaded["checked"] = time.time()
    try:
        with transaction() as conn:
            row = conn.execute(select(github_app_config).where(github_app_config.c.id == 1)).mappings().first()
    except Exception as exc:
        logger.error("Could not read GitHub App settings: %s", exc)
        return
    with _lock:
        if row is None:
            if _loaded["source"] == "app":
                for f in _FIELDS:
                    setattr(config, f, "")
            _loaded.update(source=None, row=None)
            return
        plain = crypto.decrypt(row["secrets_encrypted"]) if crypto.is_configured() else None
        if plain is None:
            logger.error("GitHub App settings are stored but can't be decrypted: check SECRETS_ENCRYPTION_KEY")
            _loaded.update(source=None, row=None)
            return
        secrets_ = json.loads(plain)
        config.GITHUB_APP_ID = row["app_id"]
        config.GITHUB_APP_SLUG = row["slug"]
        config.GITHUB_CLIENT_ID = row["client_id"]
        config.GITHUB_CLIENT_SECRET = secrets_["client_secret"]
        config.GITHUB_WEBHOOK_SECRET = secrets_["webhook_secret"]
        config.GITHUB_APP_PRIVATE_KEY = secrets_["pem"]
        _loaded.update(source="app", row=dict(row))


# ---------------------------------------------------------------------------
# Manifest
# ---------------------------------------------------------------------------

def check_webhook_url(url: str) -> str:
    url = url.strip()
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname:
        raise SetupError("The webhook URL must start with https://")
    host = parts.hostname.lower()
    if host in ("localhost", "0.0.0.0") or host.startswith("127.") or host.endswith(".local") or host == "::1":
        raise SetupError("GitHub can't reach your computer directly. Use a smee.io channel (click Create one) "
                         "or your server's public address.")
    return url


def build_manifest(name: str, webhook_url: str, public: bool, organization: Optional[str]) -> Dict[str, Any]:
    """The manifest and where the browser should POST it."""
    name = name.strip()
    if not name or len(name) > MAX_NAME:
        raise SetupError(f"Give the app a name of 1 to {MAX_NAME} characters.")
    org = (organization or "").strip()
    if org and not _ORG.match(org):
        raise SetupError("That isn't a valid GitHub organization name.")
    site = config.SITE_URL.rstrip("/")
    manifest = {
        "name": name,
        "url": site,
        "description": "Reviews pull requests automatically and comments on the lines that matter.",
        "hook_attributes": {"url": check_webhook_url(webhook_url), "active": True},
        "redirect_url": f"{site}/modules/code-reviewer/github/setup",
        # After an install GitHub asks the user to authorize, then sends them here with ?code=
        "callback_urls": [f"{site}/modules/code-reviewer/github"],
        "request_oauth_on_install": True,
        "public": bool(public),
        "default_permissions": {"pull_requests": "write", "contents": "read", "metadata": "read"},
        "default_events": ["pull_request"],
    }
    base = f"https://github.com/organizations/{org}" if org else "https://github.com"
    return {"post_url": f"{base}/settings/apps/new", "manifest": manifest}


# ---------------------------------------------------------------------------
# Conversion and storage
# ---------------------------------------------------------------------------

def convert(code: str) -> Dict[str, Any]:
    """Exchange the manifest code for the app's credentials (GitHub needs no auth for this)."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", code or ""):
        raise SetupError("GitHub sent back an invalid code. Start the setup again.")
    try:
        res = httpx.post(f"{API}/app-manifests/{code}/conversions", headers=HEADERS, timeout=TIMEOUT)
    except httpx.HTTPError as exc:
        raise GitHubError(f"Couldn't reach GitHub: {type(exc).__name__}")
    if res.status_code == 404:
        raise SetupError("This setup link has expired or was already used. Start the setup again.")
    if res.status_code >= 300:
        raise GitHubError(f"GitHub answered {res.status_code} when finishing the app setup.", res.status_code)
    data = res.json()
    missing = [k for k in ("id", "slug", "client_id", "client_secret", "webhook_secret", "pem") if not data.get(k)]
    if missing:
        raise GitHubError(f"GitHub's answer is missing {', '.join(missing)}.")
    return data


def save(data: Dict[str, Any], webhook_url: Optional[str], user_id: str) -> Dict[str, Any]:
    secrets_ = json.dumps({"client_secret": data["client_secret"], "webhook_secret": data["webhook_secret"],
                           "pem": data["pem"]})
    values = dict(app_id=str(data["id"]), slug=data["slug"], client_id=data["client_id"],
                  owner_login=(data.get("owner") or {}).get("login"), html_url=data.get("html_url"),
                  webhook_url=webhook_url, secrets_encrypted=crypto.encrypt(secrets_), created_by=user_id)
    with transaction() as conn:
        conn.execute(pg_insert(github_app_config).values(id=1, **values)
                     .on_conflict_do_update(index_elements=["id"], set_=values))
    load(force=True)
    return stored_info() or {}


def forget() -> None:
    with transaction() as conn:
        conn.execute(delete(github_app_config))
    load(force=True)


def new_smee_channel() -> str:
    """A fresh https://smee.io/<id> channel that forwards GitHub's webhooks to a local machine."""
    try:
        res = httpx.head("https://smee.io/new", follow_redirects=False, timeout=10)
    except httpx.HTTPError as exc:
        raise GitHubError(f"Couldn't reach smee.io: {type(exc).__name__}")
    location = res.headers.get("location", "")
    if not re.fullmatch(r"https://smee\.io/[A-Za-z0-9]+", location):
        raise GitHubError("smee.io didn't return a channel. Open https://smee.io/new and paste the URL instead.")
    return location
