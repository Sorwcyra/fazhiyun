"""FastAPI 依赖：认证、角色校验、知识库授权。"""

from __future__ import annotations

from fastapi import Depends, Header, Request
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import decode_access_token, session_stamp
from app.models import KnowledgeBase, User
from app.utils.enums import Role
from app.utils.errors import forbidden, not_found, unauthorized


def get_current_user(
    request: Request,
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> User:
    token = None
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
    if not token:
        raise unauthorized()
    payload = decode_access_token(token)
    if not payload or not payload.get("sub"):
        raise unauthorized()
    user = db.get(User, payload["sub"])
    if not user or user.status != "active":
        raise unauthorized("账号不存在或已停用")
    if payload.get("stamp") != session_stamp(user):
        raise unauthorized("账号信息已变更，请重新登录")
    return user


def require_roles(*roles: str):
    def _checker(user: User = Depends(get_current_user)) -> User:
        if user.role not in roles:
            raise forbidden(f"该操作需要角色：{'/'.join(roles)}")
        return user

    return _checker


require_admin = require_roles(Role.SYS_ADMIN)


def get_authorized_kb(kb_id: str, user: User, db: Session) -> KnowledgeBase:
    """校验用户对知识库的访问权限。"""
    kb = db.get(KnowledgeBase, kb_id)
    if not kb:
        raise not_found("知识库")
    if kb.visibility == "shared":
        return kb
    if kb.owner_id == user.id or user.role == Role.SYS_ADMIN:
        return kb
    raise forbidden("无权访问该知识库")


def get_manageable_kb(kb_id: str, user: User, db: Session) -> KnowledgeBase:
    """校验知识库的管理权限（导入/删除/重建索引）。"""
    kb = db.get(KnowledgeBase, kb_id)
    if not kb:
        raise not_found("知识库")
    if kb.owner_id == user.id or user.role == Role.SYS_ADMIN:
        return kb
    raise forbidden("无权管理该知识库")
