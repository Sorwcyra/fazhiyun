"""认证接口。"""

from __future__ import annotations

from fastapi import APIRouter, Depends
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


@router.post("/users", response_model=UserOut, status_code=201)
def create_user(
    username: str,
    password: str,
    role: str = Role.USER,
    display_name: str = "",
    _: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> UserOut:
    if role not in Role.ALL:
        raise bad_request(f"非法角色：{role}")
    if db.query(User).filter(User.username == username).first():
        raise conflict("用户名已存在")
    user = User(
        id=new_id("usr"),
        username=username,
        display_name=display_name or username,
        password_hash=hash_password(password),
        role=role,
    )
    db.add(user)
    audit.record(db, action="user.create", actor="admin", object_type="user", object_id=user.id)
    db.commit()
    return UserOut.model_validate(user)
