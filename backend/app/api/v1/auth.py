"""认证接口。"""

from __future__ import annotations

import re

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import or_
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
from app.utils.errors import bad_request, conflict, not_found, unauthorized

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login", response_model=TokenOut)
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> TokenOut:
    user = db.query(User).filter(User.username == payload.username).one_or_none()
    if not user or not verify_password(payload.password, user.password_hash):
        raise unauthorized("用户名或密码错误")
    if user.status != "active":
        raise unauthorized("账号已停用")
    token = create_access_token(user)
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
    db.refresh(user)
    return user


@router.post("/register", response_model=TokenOut, status_code=201)
def register(payload: Registration, db: Session = Depends(get_db)):
    user = add_account(db, payload, Role.USER)
    return TokenOut(access_token=create_access_token(user), user=UserOut.model_validate(user))


@router.post("/users", response_model=UserOut, status_code=201)
def create_user(payload: AdminCreate, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    return add_account(db, payload, payload.role, admin.id)


class AccountUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    display_name: str | None = None
    status: str | None = None
    role: str | None = None
    password: str | None = None


@router.get("/users")
def list_users(
    q: str = Query("", max_length=64),
    page: int = Query(1, ge=1),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    users = db.query(User)
    if q.strip():
        users = users.filter(
            or_(
                User.username.contains(q.strip(), autoescape=True),
                User.display_name.contains(q.strip(), autoescape=True),
            )
        )
    rows = users.order_by(User.created_at.desc(), User.id).offset((page - 1) * 20).limit(20).all()
    return {"total": users.count(), "items": [UserOut.model_validate(u) for u in rows]}


@router.patch("/users/{uid}", response_model=UserOut)
def update_user(uid: str, payload: AccountUpdate, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    if uid == admin.id:
        raise bad_request("请勿通过管理界面修改自己的账号")
    target = db.query(User).filter(User.id == uid).with_for_update().one_or_none()
    if target is None:
        raise not_found("用户")
    if payload.display_name is not None:
        name = payload.display_name.strip()
        if not name or len(name) > 64:
            raise bad_request("昵称须为 1～64 个字符")
        target.display_name = name
    if payload.role is not None:
        if payload.role not in Role.ALL:
            raise bad_request("无效角色")
        target.role = payload.role
    if payload.status is not None:
        if payload.status not in ("active", "disabled"):
            raise bad_request("无效账号状态")
        target.status = payload.status
    if payload.password is not None:
        validate_password(payload.password)
        target.password_hash = hash_password(payload.password)
    audit.record(
        db,
        action="user.update",
        actor=admin.id,
        object_type="user",
        object_id=uid,
        detail={"fields": sorted(payload.model_fields_set)},
    )
    db.commit()
    db.refresh(target)
    return target


class PasswordChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    current_password: str
    new_password: str


@router.put("/me/password", response_model=TokenOut)
def change_password(payload: PasswordChange, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    target = db.query(User).filter(User.id == user.id).populate_existing().with_for_update().one()
    if target.status != "active" or not verify_password(payload.current_password, target.password_hash):
        raise bad_request("当前密码有误")
    validate_password(payload.new_password)
    if payload.current_password == payload.new_password:
        raise bad_request("新密码不能与当前密码相同")
    target.password_hash = hash_password(payload.new_password)
    audit.record(db, action="user.password_change", actor=user.id, object_type="user", object_id=user.id)
    db.commit()
    db.refresh(target)
    return TokenOut(access_token=create_access_token(target), user=UserOut.model_validate(target))
