"""
core/llm_routing.py
===================
Which model, and whose API key, each AI call uses.

In Settings -> AI models a workspace owner chooses:

  - a default model: the included models (the server's own keys, when the
    server offers them) or a model on one of the workspace's own keys
  - optionally a different model for each module
  - whether to fall back to the included models when the workspace's key
    fails (rejected, out of credit, rate limited, provider down)

`resolve(workspace_id, module)` turns that into a Route. Entry points put the
route in place with `scope(...)` or `use(route)` (HTTP endpoints, the review and
research worker threads, workflow runs, GitHub PR reviews), and
core/llm_client.py reads it with `current()`. Streaming responses produced by a
generator pass the route to llm_client explicitly instead: each step of such a
generator runs in a fresh copy of the request context, so a context variable set
in one step is gone in the next.

Without a scope, calls use the included models, as before keys could be added.
"""

import logging
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any, Dict, Iterator, List, Optional

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError

from app import config
from app.core import crypto, llm_providers
from app.core.db import transaction
from app.core.llm_connectors import Credential
from app.core.llm_errors import LLMNotConfigured
from app.core.schema import llm_keys, llm_settings

logger = logging.getLogger(__name__)

# Modules whose model can be chosen. The Prompt library picks a model for each run instead.
MODULES: Dict[str, str] = {
    "research-assistant": "Research Assistant",
    "code-reviewer": "Code Reviewer",
    "web-research-agent": "Web Research",
    "workflow-automation": "Workflows",
}
MAX_KEYS = 20

NO_MODEL = ("No AI model is set up for this workspace. A workspace owner can add an API key "
            "in Settings → AI models.")


# ---------------------------------------------------------------------------
# Included models (the server's keys)
# ---------------------------------------------------------------------------

def platform_available() -> bool:
    return config.PLATFORM_LLM_ENABLED and bool(config.OPENROUTER_API_KEY or config.GEMINI_API_KEY)


def platform_label() -> Optional[str]:
    if not platform_available():
        return None
    if config.OPENROUTER_API_KEY:
        return f"OpenRouter · {config.OPENROUTER_MODEL}"
    return "Google Gemini"


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Route:
    workspace_id: Optional[str] = None
    module: Optional[str] = None
    credential: Optional[Credential] = None   # None: the included models
    model: str = ""                           # with the included models, "" = the server's default
    fallback: bool = False                    # own key failed -> retry on the included models
    embed_key: Optional[str] = field(default=None, repr=False)   # Gemini key for document embeddings

    @property
    def own_key(self) -> bool:
        return self.credential is not None

    def describe(self) -> str:
        if self.credential is None:
            return f"Included models ({platform_label() or 'not available'})"
        return f"{self.credential.name} · {self.model}"


def included_route(workspace_id: Optional[str] = None, module: Optional[str] = None,
                   embed_key: Optional[str] = None) -> Route:
    if not platform_available():
        raise LLMNotConfigured(NO_MODEL)
    return Route(workspace_id, module, embed_key=embed_key or config.GEMINI_API_KEY or None)


def resolve(workspace_id: str, module: Optional[str] = None) -> Route:
    """The route for a module in a workspace. Raises LLMNotConfigured if there is none."""
    settings = get_settings(workspace_id)
    choice = (settings["modules"].get(module) if module else None) or settings["default"]
    embed_key = _embed_key(workspace_id)
    platform = platform_available()

    if not choice or not choice.get("key_id"):
        if not platform:
            raise LLMNotConfigured(NO_MODEL)
        return Route(workspace_id, module, embed_key=embed_key)

    cred = credential(workspace_id, choice["key_id"])
    if cred is None:
        if settings["fallback_to_platform"] and platform:
            logger.warning("[llm] workspace %s: chosen key %s is gone or unreadable; using included models",
                           workspace_id, choice["key_id"])
            return Route(workspace_id, module, embed_key=embed_key)
        where = MODULES.get(module or "", "this workspace")
        raise LLMNotConfigured(f"The API key chosen for {where} was removed or can't be read. "
                               "A workspace owner can pick another in Settings → AI models.")
    return Route(workspace_id, module, cred, choice.get("model") or "",
                 fallback=bool(settings["fallback_to_platform"] and platform), embed_key=embed_key)


def _embed_key(workspace_id: str) -> Optional[str]:
    """The workspace's own Gemini key if it has one, else the server's (when included models are on)."""
    for row in list_keys(workspace_id):
        if row["provider"] == "gemini":
            key = _decrypt(row["key_encrypted"])
            if key:
                return key
    if config.PLATFORM_LLM_ENABLED and config.GEMINI_API_KEY:
        return config.GEMINI_API_KEY
    return None


# ---------------------------------------------------------------------------
# The route for the code running now
# ---------------------------------------------------------------------------

_current: ContextVar[Optional[Route]] = ContextVar("llm_route", default=None)


@contextmanager
def use(route: Route) -> Iterator[Route]:
    token = _current.set(route)
    try:
        yield route
    finally:
        _current.reset(token)


@contextmanager
def scope(workspace_id: str, module: Optional[str] = None) -> Iterator[Route]:
    """Resolve the workspace's route for `module` and use it for the calls inside the block."""
    with use(resolve(workspace_id, module)) as route:
        yield route


def current() -> Route:
    """The route in place, or the included models when there is none."""
    return _current.get() or included_route()


def peek() -> Optional[Route]:
    return _current.get()


# ---------------------------------------------------------------------------
# Keys
# ---------------------------------------------------------------------------

def _decrypt(token: str) -> Optional[str]:
    try:
        return crypto.decrypt(token)
    except crypto.SecretsNotConfigured:
        return None


def _hint(api_key: str) -> str:
    return "…" + api_key[-4:] if len(api_key) >= 8 else "…"


def list_keys(workspace_id: str) -> List[Dict[str, Any]]:
    with transaction() as conn:
        return [dict(r) for r in conn.execute(
            select(llm_keys).where(llm_keys.c.workspace_id == workspace_id).order_by(llm_keys.c.created_at)
        ).mappings()]


def get_key(workspace_id: str, key_id: str) -> Optional[Dict[str, Any]]:
    if not _is_uuid(key_id):
        return None
    with transaction() as conn:
        row = conn.execute(select(llm_keys).where(llm_keys.c.workspace_id == workspace_id,
                                                  llm_keys.c.id == key_id)).mappings().first()
    return dict(row) if row else None


def credential(workspace_id: str, key_id: str) -> Optional[Credential]:
    row = get_key(workspace_id, key_id)
    if row is None or llm_providers.get(row["provider"]) is None:
        return None
    api_key = _decrypt(row["key_encrypted"])
    if not api_key:
        return None
    return Credential(str(row["id"]), row["provider"], row["label"], api_key, row["base_url"])


def credential_for_provider(workspace_id: str, provider: str) -> Optional[Credential]:
    """The workspace's first key for a provider (the Prompt library's provider names)."""
    for row in list_keys(workspace_id):
        if row["provider"] == provider:
            cred = credential(workspace_id, str(row["id"]))
            if cred:
                return cred
    return None


def unsaved_credential(provider: str, api_key: str, base_url: Optional[str], label: str = "") -> Credential:
    """A credential for testing a key before it's saved."""
    spec = llm_providers.PROVIDERS[provider]
    return Credential("unsaved", provider, label or spec.name, api_key, base_url)


class DuplicateLabel(ValueError):
    pass


def add_key(workspace_id: str, user_id: str, provider: str, label: str, api_key: str,
            base_url: Optional[str]) -> Dict[str, Any]:
    with transaction() as conn:
        count = conn.execute(select(func.count()).select_from(llm_keys)
                             .where(llm_keys.c.workspace_id == workspace_id)).scalar_one()
        if count >= MAX_KEYS:
            raise ValueError(f"A workspace can have at most {MAX_KEYS} keys.")
        try:
            with conn.begin_nested():
                row = conn.execute(llm_keys.insert().values(
                    workspace_id=workspace_id, provider=provider, label=label, base_url=base_url,
                    key_encrypted=crypto.encrypt(api_key), key_hint=_hint(api_key), created_by=user_id,
                ).returning(*llm_keys.c)).mappings().one()
        except IntegrityError:
            raise DuplicateLabel(f"There's already a key named “{label}”.")
    return dict(row)


def update_key(workspace_id: str, key_id: str, *, label: Optional[str] = None, api_key: Optional[str] = None,
               base_url: Optional[str] = None) -> Optional[Dict[str, Any]]:
    values: Dict[str, Any] = {"updated_at": func.now()}
    if label is not None:
        values["label"] = label
    if api_key is not None:
        values.update(key_encrypted=crypto.encrypt(api_key), key_hint=_hint(api_key))
    if base_url is not None:
        values["base_url"] = base_url
    with transaction() as conn:
        try:
            with conn.begin_nested():
                row = conn.execute(update(llm_keys).where(llm_keys.c.workspace_id == workspace_id,
                                                          llm_keys.c.id == key_id)
                                   .values(**values).returning(*llm_keys.c)).mappings().first()
        except IntegrityError:
            raise DuplicateLabel(f"There's already a key named “{label}”.")
    return dict(row) if row else None


def delete_key(workspace_id: str, key_id: str) -> bool:
    """Delete a key; modules that used it go back to the workspace default (or the included models)."""
    with transaction() as conn:
        gone = conn.execute(delete(llm_keys).where(llm_keys.c.workspace_id == workspace_id, llm_keys.c.id == key_id)
                            .returning(llm_keys.c.id)).first()
        if gone is None:
            return False
        row = conn.execute(select(llm_settings).where(llm_settings.c.workspace_id == workspace_id)
                           .with_for_update()).mappings().first()
        if row is not None:
            default = row["default_choice"]
            if default and default.get("key_id") == key_id:
                default = None
            modules = {m: c for m, c in (row["module_choices"] or {}).items() if c.get("key_id") != key_id}
            conn.execute(update(llm_settings).where(llm_settings.c.workspace_id == workspace_id)
                         .values(default_choice=default, module_choices=modules, updated_at=func.now()))
    return True


def key_out(row: Dict[str, Any]) -> Dict[str, Any]:
    spec = llm_providers.get(row["provider"])
    return {"id": str(row["id"]), "provider": row["provider"], "provider_name": spec.name if spec else row["provider"],
            "label": row["label"], "base_url": row["base_url"], "hint": row["key_hint"],
            "readable": _decrypt(row["key_encrypted"]) is not None,
            "created_at": row["created_at"].isoformat(), "updated_at": row["updated_at"].isoformat()}


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------

def get_settings(workspace_id: str) -> Dict[str, Any]:
    with transaction() as conn:
        row = conn.execute(select(llm_settings).where(llm_settings.c.workspace_id == workspace_id)).mappings().first()
    if row is None:
        return {"default": None, "modules": {}, "fallback_to_platform": True, "updated_at": None}
    return {"default": row["default_choice"] or None,
            "modules": {m: c for m, c in (row["module_choices"] or {}).items() if m in MODULES and c},
            "fallback_to_platform": row["fallback_to_platform"], "updated_at": row["updated_at"]}


def save_settings(workspace_id: str, user_id: str, default: Optional[Dict[str, Any]],
                  modules: Dict[str, Dict[str, Any]], fallback: bool) -> None:
    values = dict(default_choice=default, module_choices=modules, fallback_to_platform=fallback,
                  updated_by=user_id, updated_at=func.now())
    with transaction() as conn:
        conn.execute(pg_insert(llm_settings).values(workspace_id=workspace_id, **values)
                     .on_conflict_do_update(index_elements=["workspace_id"], set_=values))


def _is_uuid(value: str) -> bool:
    import uuid
    try:
        uuid.UUID(str(value))
        return True
    except ValueError:
        return False
