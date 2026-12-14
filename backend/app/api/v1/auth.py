"""认证接口。"""

from __future__ import annotations

import re

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_admin
from app.core.db import get_db
from app.core.security import create_access_token, hash_password, verify_password
from app.models import User
from app.schemas import LoginRequest, TokenOut, UserOut
from app.services import audit
from app.utils import new_id
from app.utils.enums import Role
from app.utils.errors import bad_request, conflict, unauthorized

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login", response_model=TokenOut)
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> TokenOut:
    user = db.query(User).filter(User.username == payload.username).one_or_none()
    if not user or not verify_password(payload.password, user.password_hash):
        raise unauthorized("用户名或密码错误")
    if user.status != "active":
        raise unauthorized("账号已停用")
    token = create_access_token(user.id, user.role)
    return TokenOut(access_token=token, user=UserOut.model_validate(user))


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)) -> UserOut:
    return UserOut.model_validate(user)


class Registration(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str
    password: str
    display_name: str = ""


class AdminCreate(Registration):
    role: str = Role.USER


def validate_password(password: str):
    if len(password) < 8 or len(password.encode()) > 72 or not password.strip():
        raise bad_request("密码至少 8 个字符，最多 72 个 UTF-8 字节，不能全为空格")


def add_account(db: Session, payload: Registration, role: str, actor: str | None = None) -> User:
    username = payload.username.strip()
    if not re.fullmatch(r"[A-Za-z0-9_.-]{3,32}", username):
        raise bad_request("用户名须为 3～32 位字母、数字、点、下划线或短横线")
    validate_password(payload.password)
    name = payload.display_name.strip() or username
    if len(name) > 64:
        raise bad_request("昵称最多 64 个字符")
    if role not in Role.ALL:
        raise bad_request("无效角色")
    if db.query(User).filter(User.username == username).first():
        raise conflict("用户名已存在，请换一个或直接登录")
    user = User(
        id=new_id("usr"), username=username, display_name=name, password_hash=hash_password(payload.password), role=role
    )
    db.add(user)
    audit.record(
        db,
        action="user.create" if actor else "user.register",
        actor=actor or user.id,
        object_type="user",
        object_id=user.id,
    )
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise conflict("账号创建失败，请检查用户名是否重复") from None
    return user


@router.post("/register", response_model=TokenOut, status_code=201)
def register(payload: Registration, db: Session = Depends(get_db)):
    user = add_account(db, payload, Role.USER)
    return TokenOut(access_token=create_access_token(user.id, user.role), user=UserOut.model_validate(user))


@router.post("/users", response_model=UserOut, status_code=201)
def create_user(payload: AdminCreate, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    return add_account(db, payload, payload.role, admin.id)
