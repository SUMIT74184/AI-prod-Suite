"""
routers/api_tokens.py
=====================
Personal access tokens for the `lumina` CLI (Settings → Access tokens).

    GET    /api/py/tokens            your tokens in the current workspace
    POST   /api/py/tokens            { name, expires_in_days } → the token, shown once
    DELETE /api/py/tokens/{id}       revoke one of your tokens
    DELETE /api/py/tokens/current    revoke the token making the request (`lumina logout`)

Creating, listing and revoking by id need a browser session: a token can't be
used to make or see other tokens.
"""

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.core import api_tokens
from app.core.auth import AuthContext, audit, current_ctx, require_session

router = APIRouter(prefix="/api/py/tokens", tags=["Access tokens"])


class CreateTokenRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    expires_in_days: Optional[int] = Field(default=90, ge=1, le=365)   # null → never expires


@router.get("")
def list_tokens(ctx: AuthContext = Depends(require_session)) -> List[Dict[str, Any]]:
    return api_tokens.list_for(ctx.user_id, ctx.workspace_id)


@router.post("", status_code=201)
def create_token(req: CreateTokenRequest, ctx: AuthContext = Depends(require_session)) -> Dict[str, Any]:
    try:
        created = api_tokens.create(ctx.user_id, ctx.workspace_id, req.name.strip(), req.expires_in_days)
    except api_tokens.TooManyTokens:
        raise HTTPException(status_code=409, detail=f"You already have {api_tokens.MAX_ACTIVE_PER_USER} active "
                                                    "tokens in this workspace. Revoke one first.")
    audit(ctx, "api_token.created", "api_token", created["id"], {"name": created["name"]})
    return created


@router.delete("/current", status_code=204)
def revoke_current(ctx: AuthContext = Depends(current_ctx)) -> None:
    if not ctx.token_id:
        raise HTTPException(status_code=400, detail="This request wasn't made with an access token.")
    api_tokens.revoke(ctx.user_id, ctx.token_id)
    audit(ctx, "api_token.revoked", "api_token", ctx.token_id, {"by": "cli"})


@router.delete("/{token_id}", status_code=204)
def revoke_token(token_id: str, ctx: AuthContext = Depends(require_session)) -> None:
    try:
        import uuid
        uuid.UUID(token_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="Token not found.")
    if not api_tokens.revoke(ctx.user_id, token_id):
        raise HTTPException(status_code=404, detail="Token not found.")
    audit(ctx, "api_token.revoked", "api_token", token_id, {"by": "web"})
