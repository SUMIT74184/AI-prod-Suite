"""
Test setup: a real Postgres test database and real Clerk-style tokens.

Tokens are RS256 JWTs signed with a key made here; the auth module is pointed
at a fake key set, so verification runs exactly as in production.

Needs the dev database container (docker compose up -d db) and:
    createdb prodsuite_test; DATABASE_URL=...prodsuite_test alembic upgrade head
"""

import os
import time
import uuid

os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://prodsuite:prodsuite_dev@localhost:5433/prodsuite_test")
os.environ["CLERK_PUBLISHABLE_KEY"] = ""
os.environ["CLERK_SECRET_KEY"] = ""          # never call Clerk from tests
os.environ["CORS_ORIGINS"] = "http://localhost:3000"
# A fixed test key for encrypting webhook URLs
os.environ["SECRETS_ENCRYPTION_KEY"] = "dGVzdC1rZXktZm9yLXByb2RzdWl0ZS10ZXN0cy0zMmI="
# Tests drive the workflow worker themselves (Worker.drain), never a background thread
os.environ["WORKFLOW_WORKER"] = "off"
import tempfile
os.environ["WORKFLOW_FILES_DIR"] = tempfile.mkdtemp(prefix="workflow-files-")

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from sqlalchemy import text

ISSUER = "https://test.clerk.accounts.dev"
_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


class _FakeJWKS:
    """Stands in for PyJWKClient: always returns our public key."""

    class _Signing:
        key = _KEY.public_key()

    def get_signing_key_from_jwt(self, token):
        return self._Signing()


def make_token(user_id: str, *, key=_KEY, issuer=ISSUER, expires_in=60, azp="http://localhost:3000") -> str:
    now = int(time.time())
    claims = {"sub": user_id, "iss": issuer, "iat": now, "nbf": now, "exp": now + expires_in, "sid": "sess_test"}
    if azp:
        claims["azp"] = azp
    return jwt.encode(claims, key, algorithm="RS256")


def new_user_id() -> str:
    return "user_" + uuid.uuid4().hex[:24]


@pytest.fixture(scope="session")
def app():
    from app.core.auth import verifier
    verifier.configure(ISSUER, jwks=_FakeJWKS())
    from app.main import app as fastapi_app
    return fastapi_app


@pytest.fixture(autouse=True)
def clean_db():
    from app.core.db import engine
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE users, workspaces, memberships, conversations, messages, prompts, "
                          "prompt_versions, prompt_runs, audit_events, github_installations, pr_reviews, "
                          "workspace_invites, notification_channels, workflows, workflow_versions, workflow_runs, "
                          "step_runs, run_events, workflow_files, github_app_config, workflow_secrets, workflow_hooks, "
                          "workflow_schedules, workflow_table_rows, workspace_policies, llm_keys, llm_settings "
                          "RESTART IDENTITY CASCADE"))
    from app.core import auth
    auth._last_seen.clear()
    yield


@pytest.fixture
def client(app):
    return TestClient(app)


class User:
    """A signed-in test user: user.get('/api/py/me') sends their token."""

    def __init__(self, client: TestClient, user_id: str | None = None):
        self.client = client
        self.id = user_id or new_user_id()

    def headers(self, workspace: str | None = None) -> dict:
        h = {"Authorization": f"Bearer {make_token(self.id)}"}
        if workspace:
            h["X-Workspace-Id"] = workspace
        return h

    def request(self, method, url, workspace=None, **kw):
        return self.client.request(method, url, headers=self.headers(workspace), **kw)

    def get(self, url, **kw): return self.request("GET", url, **kw)
    def post(self, url, **kw): return self.request("POST", url, **kw)
    def patch(self, url, **kw): return self.request("PATCH", url, **kw)
    def delete(self, url, **kw): return self.request("DELETE", url, **kw)

    def me(self) -> dict:
        res = self.get("/api/py/me")
        assert res.status_code == 200, res.text
        return res.json()


@pytest.fixture
def alice(client):
    return User(client)


@pytest.fixture
def bob(client):
    return User(client)
