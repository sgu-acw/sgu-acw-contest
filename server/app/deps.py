"""Bearer 会话鉴权依赖（区分监考员会话与参赛机客户端会话）。"""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import Depends, Header, HTTPException
from sqlmodel import Session, select

from .crypto import hash_token
from .db import get_session
from .models import ContestSession, ProctorSession, utcnow


def _extract_bearer(authorization: str | None) -> str:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="缺少 Bearer 凭证")
    token = authorization[7:].strip()
    if not token:
        raise HTTPException(status_code=401, detail="Bearer 凭证为空")
    return token


def _as_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def require_proctor(
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_session),
) -> ProctorSession:
    token = _extract_bearer(authorization)
    sess = db.exec(
        select(ProctorSession).where(ProctorSession.token_hash == hash_token(token))
    ).first()
    if sess is None or _as_utc(sess.expires_at) <= utcnow():
        raise HTTPException(status_code=401, detail="监考会话无效或已过期")
    if not sess.is_admin:
        raise HTTPException(status_code=403, detail="需要管理员/监考员权限")
    return sess


def require_client_session(
    session_id: str,
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_session),
) -> ContestSession:
    token = _extract_bearer(authorization)
    sess = db.exec(select(ContestSession).where(ContestSession.session_id == session_id)).first()
    if sess is None or sess.token_hash != hash_token(token):
        raise HTTPException(status_code=401, detail="参赛会话凭证无效")
    return sess
