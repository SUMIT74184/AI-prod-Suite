"""
routers/llm_settings.py
=======================
Settings -> AI models: the workspace's own API keys and which model each module uses.

    GET    /api/py/ai                     providers, keys (never the key itself), choices,
                                          and what each module uses right now (any member)
    PUT    /api/py/ai/settings            default model, per-module models, fallback (owner)
    POST   /api/py/ai/keys                add a key; checked against the provider first (owner)
    PATCH  /api/py/ai/keys/{id}           rename it or replace the key (owner)
    DELETE /api/py/ai/keys/{id}           modules that used it go back to the default (owner)
    GET    /api/py/ai/keys/{id}/models    the models the key can use (any member; the
                                          Prompt library lists them)
    POST   /api/py/ai/keys/{id}/test      list models, and with a model, a one-line reply (owner)

How calls are routed: core/llm_routing.py.
"""

import re
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.core import crypto, llm_connectors, llm_providers, llm_routing
from app.core.auth import AuthContext, audit, require_role
from app.core.llm_errors import LLMNotConfigured

router = APIRouter(prefix="/api/py/ai", tags=["AI models"])

MODELS_TTL_S = 600
_models_cache: Dict[Tuple[str, str], Tuple[float, List[Dict[str, Any]]]] = {}
_models_lock = threading.Lock()
_MODEL_ID = re.compile(r"^[\w.:/@+\-]{1,200}$")


def _no_encryption() -> HTTPException:
    return HTTPException(status_code=503, detail="The server can't store API keys yet: set SECRETS_ENCRYPTION_KEY "
                                                 "in backend/.env (see docs/setup.md).")


def _overview(ctx: AuthContext) -> Dict[str, Any]:
    keys = llm_routing.list_keys(ctx.workspace_id)
    settings = llm_routing.get_settings(ctx.workspace_id)
    current = {}
    for module, label in llm_routing.MODULES.items():
        try:
            route = llm_routing.resolve(ctx.workspace_id, module)
            current[module] = {"ok": True, "description": route.describe(), "own_key": route.own_key,
                               "fallback": route.fallback}
        except LLMNotConfigured as exc:
            current[module] = {"ok": False, "description": str(exc), "own_key": False, "fallback": False}
    return {
        "can_edit": ctx.has_role("owner"),
        "encryption_configured": crypto.is_configured(),
        "platform": {"available": llm_routing.platform_available(), "label": llm_routing.platform_label()},
        "providers": llm_providers.public_list(),
        "modules": [{"id": k, "label": v} for k, v in llm_routing.MODULES.items()],
        "keys": [llm_routing.key_out(r) for r in keys],
        "default": settings["default"],
        "module_choices": settings["modules"],
        "fallback_to_platform": settings["fallback_to_platform"],
        "current": current,
        "max_keys": llm_routing.MAX_KEYS,
        "updated_at": settings["updated_at"].isoformat() if settings["updated_at"] else None,
    }


@router.get("")
def get_overview(ctx: AuthContext = Depends(require_role("viewer"))) -> Dict[str, Any]:
    return _overview(ctx)


# ---------------------------------------------------------------------------
# Model choices
# ---------------------------------------------------------------------------

class Choice(BaseModel):
    key_id: Optional[str] = None      # None: the included models
    model: str = ""


class SettingsRequest(BaseModel):
    default: Optional[Choice] = None
    module_choices: Dict[str, Optional[Choice]] = Field(default_factory=dict)
    fallback_to_platform: bool = True


def _check_choice(ctx: AuthContext, choice: Optional[Choice], where: str) -> Optional[Dict[str, str]]:
    if choice is None or not choice.key_id:
        if not llm_routing.platform_available():
            raise HTTPException(status_code=400, detail=f"{where}: this server doesn't offer included models. "
                                                        "Choose a model on one of your keys.")
        return None
    if llm_routing.get_key(ctx.workspace_id, choice.key_id) is None:
        raise HTTPException(status_code=400, detail=f"{where}: that key no longer exists.")
    model = choice.model.strip()
    if not _MODEL_ID.match(model):
        raise HTTPException(status_code=400, detail=f"{where}: choose a model for the key.")
    return {"key_id": choice.key_id, "model": model}


@router.put("/settings")
def put_settings(req: SettingsRequest, ctx: AuthContext = Depends(require_role("owner"))) -> Dict[str, Any]:
    unknown = [m for m in req.module_choices if m not in llm_routing.MODULES]
    if unknown:
        raise HTTPException(status_code=400, detail=f"Unknown modules: {', '.join(unknown)}")
    default = _check_choice(ctx, req.default, "Default model")
    modules: Dict[str, Dict[str, Any]] = {}
    for module, choice in req.module_choices.items():
        if choice is None:
            continue                                    # same as the default
        checked = _check_choice(ctx, choice, llm_routing.MODULES[module])
        modules[module] = checked or {"key_id": None, "model": ""}
    llm_routing.save_settings(ctx.workspace_id, ctx.user_id, default, modules, req.fallback_to_platform)
    audit(ctx, "ai.settings_update", "workspace", ctx.workspace_id,
          {"default": default, "modules": modules, "fallback_to_platform": req.fallback_to_platform})
    return _overview(ctx)


# ---------------------------------------------------------------------------
# Keys
# ---------------------------------------------------------------------------

class KeyRequest(BaseModel):
    provider: str
    api_key: str = Field(min_length=1, max_length=1000)
    label: str = Field(default="", max_length=60)
    base_url: Optional[str] = Field(default=None, max_length=500)


class KeyUpdate(BaseModel):
    label: Optional[str] = Field(default=None, max_length=60)
    api_key: Optional[str] = Field(default=None, max_length=1000)
    base_url: Optional[str] = Field(default=None, max_length=500)


def _clean_key(value: str) -> str:
    key = value.strip()
    if len(key) < 8 or any(c.isspace() for c in key):
        raise HTTPException(status_code=400, detail="That doesn't look like an API key. Paste the whole key.")
    return key


def _clean_base_url(provider: str, url: Optional[str]) -> Optional[str]:
    if provider != "custom":
        return None
    if not (url or "").strip():
        raise HTTPException(status_code=400, detail="A custom endpoint needs its base URL.")
    try:
        return llm_connectors.check_base_url(url or "")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


def _probe(cred: llm_connectors.Credential) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    """(models, warning). Raises 400 if the provider rejects the key or the endpoint isn't allowed."""
    try:
        return llm_connectors.list_models(cred), None
    except httpx.HTTPStatusError as exc:
        code = exc.response.status_code
        if code in (401, 403):
            raise HTTPException(status_code=400, detail=f"{cred.spec.name} rejected this key (HTTP {code}).")
        if code == 404 and cred.provider == "custom":
            return [], "This endpoint doesn't list its models, so type the model name yourself."
        return [], f"Couldn't check the key: {exc}"
    except (httpx.TransportError, RuntimeError) as exc:
        if isinstance(exc, RuntimeError) and "private or reserved" in str(exc):
            raise HTTPException(status_code=400, detail=str(exc))
        return [], f"Couldn't reach {cred.spec.name} to check the key: {str(exc)[:200]}"


def _remember_models(key_id: str, models: List[Dict[str, Any]]) -> None:
    with _models_lock:
        _models_cache[(key_id, "")] = (time.monotonic(), models)


def _forget_models(key_id: str) -> None:
    with _models_lock:
        _models_cache.pop((key_id, ""), None)


@router.post("/keys", status_code=201)
def add_key(req: KeyRequest, ctx: AuthContext = Depends(require_role("owner"))) -> Dict[str, Any]:
    spec = llm_providers.get(req.provider)
    if spec is None:
        raise HTTPException(status_code=400, detail="Unknown provider.")
    if not crypto.is_configured():
        raise _no_encryption()
    api_key = _clean_key(req.api_key)
    base_url = _clean_base_url(req.provider, req.base_url)

    models, warning = _probe(llm_routing.unsaved_credential(req.provider, api_key, base_url))

    taken = {r["label"] for r in llm_routing.list_keys(ctx.workspace_id)}
    label = req.label.strip()
    if not label:                                   # name it after the provider, numbered if needed
        label, n = spec.name, 2
        while label in taken:
            label, n = f"{spec.name} {n}", n + 1
    try:
        row = llm_routing.add_key(ctx.workspace_id, ctx.user_id, req.provider, label, api_key, base_url)
    except llm_routing.DuplicateLabel as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    _remember_models(str(row["id"]), models)
    audit(ctx, "ai.key_add", "llm_key", str(row["id"]), {"provider": req.provider, "label": label})
    return {"key": llm_routing.key_out(row), "models": models, "warning": warning, "overview": _overview(ctx)}


@router.patch("/keys/{key_id}")
def update_key(key_id: str, req: KeyUpdate, ctx: AuthContext = Depends(require_role("owner"))) -> Dict[str, Any]:
    row = llm_routing.get_key(ctx.workspace_id, key_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Key not found.")
    label = req.label.strip() if req.label is not None else None
    if label == "":
        raise HTTPException(status_code=400, detail="Give the key a name.")
    api_key = _clean_key(req.api_key) if req.api_key else None
    base_url = _clean_base_url(row["provider"], req.base_url) if req.base_url is not None else None
    warning = None
    if api_key or base_url:
        if not crypto.is_configured():
            raise _no_encryption()
        current = llm_routing.credential(ctx.workspace_id, key_id)
        test_key = api_key or (current.api_key if current else None)
        if not test_key:
            raise HTTPException(status_code=400, detail="Paste the key again: the saved one can't be read.")
        models, warning = _probe(llm_routing.unsaved_credential(row["provider"], test_key, base_url or row["base_url"]))
        _remember_models(key_id, models)
    try:
        row = llm_routing.update_key(ctx.workspace_id, key_id, label=label, api_key=api_key, base_url=base_url)
    except llm_routing.DuplicateLabel as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    audit(ctx, "ai.key_update", "llm_key", key_id,
          {"label": label, "key_replaced": bool(api_key), "base_url_changed": bool(base_url)})
    return {"key": llm_routing.key_out(row), "warning": warning, "overview": _overview(ctx)}


@router.delete("/keys/{key_id}")
def delete_key(key_id: str, ctx: AuthContext = Depends(require_role("owner"))) -> Dict[str, Any]:
    row = llm_routing.get_key(ctx.workspace_id, key_id)
    if row is None or not llm_routing.delete_key(ctx.workspace_id, key_id):
        raise HTTPException(status_code=404, detail="Key not found.")
    _forget_models(key_id)
    audit(ctx, "ai.key_delete", "llm_key", key_id, {"provider": row["provider"], "label": row["label"]})
    return _overview(ctx)


@router.get("/keys/{key_id}/models")
def key_models(key_id: str, refresh: bool = False, ctx: AuthContext = Depends(require_role("viewer"))) -> Dict[str, Any]:
    cred = llm_routing.credential(ctx.workspace_id, key_id)
    if cred is None:
        if llm_routing.get_key(ctx.workspace_id, key_id) is None:
            raise HTTPException(status_code=404, detail="Key not found.")
        raise HTTPException(status_code=409, detail="This key can't be read any more. Paste it again.")
    with _models_lock:
        hit = _models_cache.get((key_id, ""))
    if hit and not refresh and time.monotonic() - hit[0] < MODELS_TTL_S and hit[1]:
        return {"models": hit[1], "suggested": cred.spec.suggested, "error": None}
    try:
        models = llm_connectors.list_models(cred)
        _remember_models(key_id, models)
        return {"models": models, "suggested": cred.spec.suggested, "error": None}
    except (httpx.HTTPError, RuntimeError) as exc:
        # Still usable: the page lets people type a model name
        return {"models": hit[1] if hit else [], "suggested": cred.spec.suggested, "error": str(exc)[:300]}


class TestRequest(BaseModel):
    model: str = ""


@router.post("/keys/{key_id}/test")
def test_key(key_id: str, req: TestRequest, ctx: AuthContext = Depends(require_role("owner"))) -> Dict[str, Any]:
    cred = llm_routing.credential(ctx.workspace_id, key_id)
    if cred is None:
        raise HTTPException(status_code=404, detail="Key not found, or it can't be read any more.")
    started = time.monotonic()
    try:
        models = llm_connectors.list_models(cred)
        _remember_models(key_id, models)
    except httpx.HTTPStatusError as exc:
        if not (exc.response.status_code == 404 and cred.provider == "custom"):
            return {"ok": False, "error": str(exc)[:300]}
        models = []
    except (httpx.HTTPError, RuntimeError) as exc:
        return {"ok": False, "error": str(exc)[:300]}
    reply = None
    model = req.model.strip()
    if model:
        if not _MODEL_ID.match(model):
            raise HTTPException(status_code=400, detail="That isn't a model name.")
        usage: Dict[str, Any] = {}
        try:
            reply = "".join(llm_connectors.stream(cred, model, "Reply with the single word: OK", timeout=45,
                                                  usage=usage)).strip()[:200]
        except (httpx.HTTPError, RuntimeError) as exc:
            return {"ok": False, "error": str(exc)[:300], "models": len(models)}
    audit(ctx, "ai.key_test", "llm_key", key_id, {"model": model or None})
    return {"ok": True, "models": len(models), "reply": reply, "ms": int((time.monotonic() - started) * 1000)}
