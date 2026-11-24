"""与工作坊（sgu-acw-rank-backend）OAuth 2.0 + PKCE 交互的薄封装。"""

from __future__ import annotations

from typing import Any

import httpx
from fastapi import HTTPException

from .config import get_settings


def exchange_workshop_oauth_code(
    *,
    code: str,
    redirect_uri: str,
    code_verifier: str | None = None,
    client_id: str | None = None,
    client_secret: str | None = None,
) -> dict[str, Any]:
    """用一次性授权码向工作坊换取已验证的 userinfo。

    工作坊 ``POST /api/oauth/token`` 会直接返回 ``{access_token, user, ...}``，
    此处对返回结构做校验并提取 ``user`` 字段。
    """
    settings = get_settings()
    resolved_client_id = client_id or settings.oauth_client_id
    resolved_secret = client_secret if client_id else settings.oauth_client_secret

    if not resolved_client_id:
        raise HTTPException(status_code=503, detail="服务端尚未配置工作坊 OAuth client_id")

    payload: dict[str, str] = {
        "grant_type": "authorization_code",
        "client_id": resolved_client_id,
        "code": code,
        "redirect_uri": redirect_uri,
    }
    if resolved_secret:
        payload["client_secret"] = resolved_secret
    if code_verifier:
        payload["code_verifier"] = code_verifier

    url = f"{settings.workshop_api_base.rstrip('/')}/api/oauth/token"
    headers: dict[str, str] = {}
    if settings.workshop_origin_secret:
        headers["X-Origin-Secret"] = settings.workshop_origin_secret
    try:
        resp = httpx.post(url, json=payload, headers=headers, timeout=10.0)
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=502,
            detail=f"无法连接工作坊 OAuth 认证服务：{exc}",
        ) from exc

    if resp.status_code != 200:
        detail = "工作坊 OAuth 认证失败"
        try:
            body = resp.json()
            if isinstance(body, dict) and isinstance(body.get("detail"), str):
                detail = body["detail"]
        except ValueError:
            pass
        raise HTTPException(status_code=401, detail=detail)

    body = resp.json()
    user = body.get("user") if isinstance(body, dict) else None
    if not isinstance(user, dict) or not user.get("student_id"):
        raise HTTPException(status_code=502, detail="工作坊返回的 OAuth 用户信息不完整")
    return user
