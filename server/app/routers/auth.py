"""监考员与客户端的认证入口：支持工作坊 OAuth 2.0 + PKCE 及本地应急口令登录。"""

from __future__ import annotations

import hmac
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import Session

from ..config import get_settings
from ..crypto import hash_token, new_token
from ..db import get_session
from ..deps import require_proctor
from ..models import ProctorSession, utcnow
from ..oauth_client import exchange_workshop_oauth_code
from ..schemas import DevLoginRequest, OAuthExchangeRequest

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.get("/oauth/config")
def oauth_config() -> dict:
    """前端监考看板与参赛客户端拉取工作坊 OAuth 参数。"""
    settings = get_settings()
    return {
        "workshop_public_url": settings.workshop_public_url.rstrip("/"),
        "dashboard_client_id": settings.oauth_client_id,
        "dashboard_redirect_uri": settings.oauth_redirect_uri,
        "client_oauth_client_id": settings.client_oauth_client_id or settings.oauth_client_id,
        "scopes": "profile campus nowcoder",
        "dev_login_enabled": bool(settings.bootstrap_proctor_password),
    }


@router.post("/oauth/exchange")
def oauth_exchange_proctor(
    payload: OAuthExchangeRequest,
    db: Session = Depends(get_session),
) -> dict:
    """监考看板使用工作坊 OAuth 授权码换取本地监考会话。仅允许工作坊管理员进入看板。"""
    user = exchange_workshop_oauth_code(
        code=payload.code,
        redirect_uri=payload.redirect_uri,
        code_verifier=payload.code_verifier,
    )
    if not user.get("is_admin"):
        raise HTTPException(status_code=403, detail="仅工作坊管理员可登录监考看板")

    settings = get_settings()
    raw_token = new_token()
    now = utcnow()
    sess = ProctorSession(
        token_hash=hash_token(raw_token),
        student_id=str(user["student_id"]),
        display_name=str(user.get("display_name") or user["student_id"]),
        role=str(user.get("role") or "admin"),
        is_admin=True,
        created_at=now,
        expires_at=now + timedelta(hours=settings.session_ttl_hours),
    )
    db.add(sess)
    db.commit()
    return {
        "access_token": raw_token,
        "token_type": "Bearer",
        "proctor": {
            "student_id": sess.student_id,
            "display_name": sess.display_name,
            "role": sess.role,
        },
    }


@router.post("/dev-login")
def dev_login(
    payload: DevLoginRequest,
    db: Session = Depends(get_session),
) -> dict:
    """本地应急/开发监考口令登录（工作坊不可达时的监考后台兜底通道）。"""
    settings = get_settings()
    expected = settings.bootstrap_proctor_password
    if not expected or not hmac.compare_digest(payload.password, expected):
        raise HTTPException(status_code=401, detail="监考口令错误")

    raw_token = new_token()
    now = utcnow()
    sess = ProctorSession(
        token_hash=hash_token(raw_token),
        student_id="proctor-local",
        display_name=payload.display_name.strip() or "现场监考员",
        role="admin",
        is_admin=True,
        created_at=now,
        expires_at=now + timedelta(hours=settings.session_ttl_hours),
    )
    db.add(sess)
    db.commit()
    return {
        "access_token": raw_token,
        "token_type": "Bearer",
        "proctor": {
            "student_id": sess.student_id,
            "display_name": sess.display_name,
            "role": sess.role,
        },
    }


@router.get("/me")
def me(proctor: ProctorSession = Depends(require_proctor)) -> dict:
    return {
        "student_id": proctor.student_id,
        "display_name": proctor.display_name,
        "role": proctor.role,
        "is_admin": proctor.is_admin,
        "expires_at": proctor.expires_at.isoformat(),
    }
