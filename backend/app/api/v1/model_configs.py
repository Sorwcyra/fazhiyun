"""模型配置接口：三类模型源的配置、切换与健康检查。

统一 OpenAI 兼容协议；API Key 加密存储、仅服务端读取（FZY-SRS-001 §5.7 / §9）。
"""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_admin
from app.core.config import settings
from app.core.db import get_db
from app.core.security import decrypt_secret, encrypt_secret, mask_secret
from app.models import ModelConfig, User
from app.schemas import (
    HealthCheckOut,
    ModelConfigCreate,
    ModelConfigOut,
    ModelConfigUpdate,
)
from app.services import audit
from app.services.llm_gateway import client_from_config
from app.utils import new_id
from app.utils.enums import ModelStatus, Provider
from app.utils.errors import bad_request, not_found

router = APIRouter(prefix="/model-configs", tags=["model-configs"])


def _to_out(cfg: ModelConfig) -> ModelConfigOut:
    return ModelConfigOut(
        id=cfg.id,
        name=cfg.name,
        provider=cfg.provider,
        base_url=cfg.base_url,
        api_key_masked=mask_secret(decrypt_secret(cfg.api_key_enc)),
        model_name=cfg.model_name,
        temperature=cfg.temperature,
        is_default=cfg.is_default,
        status=cfg.status,
        last_check_ok=cfg.last_check_ok,
        last_check_message=cfg.last_check_message,
    )


@router.get("", response_model=list[ModelConfigOut])
def list_configs(_: User = Depends(require_admin), db: Session = Depends(get_db)):
    rows = db.scalars(select(ModelConfig).order_by(ModelConfig.created_at.asc())).all()
    return [_to_out(c) for c in rows]


@router.post("", response_model=ModelConfigOut, status_code=201)
def create_config(
    payload: ModelConfigCreate,
    user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if payload.provider not in Provider.ALL:
        raise bad_request(f"非法模型源：{payload.provider}，可选 {sorted(Provider.ALL)}")
    if payload.is_default:
        for c in db.scalars(select(ModelConfig)).all():
            c.is_default = False
    cfg = ModelConfig(
        id=new_id("mdl"),
        name=payload.name,
        provider=payload.provider,
        base_url=payload.base_url.rstrip("/"),
        api_key_enc=encrypt_secret(payload.api_key),
        model_name=payload.model_name,
        temperature=payload.temperature,
        is_default=payload.is_default,
        status=ModelStatus.ACTIVE,
    )
    db.add(cfg)
    audit.record(
        db,
        action="model.create",
        actor=user.id,
        object_type="model_config",
        object_id=cfg.id,
        detail={"provider": cfg.provider, "model": cfg.model_name},
    )
    db.commit()
    return _to_out(cfg)


@router.put("/{config_id}", response_model=ModelConfigOut)
def update_config(
    config_id: str,
    payload: ModelConfigUpdate,
    user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    cfg = db.get(ModelConfig, config_id)
    if not cfg:
        raise not_found("模型配置")
    data = payload.model_dump(exclude_unset=True)
    if "api_key" in data:
        cfg.api_key_enc = encrypt_secret(data.pop("api_key"))
    if data.get("provider") and data["provider"] not in Provider.ALL:
        raise bad_request(f"非法模型源：{data['provider']}")
    if data.get("is_default"):
        for c in db.scalars(select(ModelConfig)).all():
            c.is_default = False
    for key, value in data.items():
        if value is not None:
            setattr(cfg, key, value)
    audit.record(
        db,
        action="model.update",
        actor=user.id,
        object_type="model_config",
        object_id=cfg.id,
        detail={"fields": list(data.keys())},
    )
    db.commit()
    return _to_out(cfg)


@router.delete("/{config_id}")
def delete_config(
    config_id: str, user: User = Depends(require_admin), db: Session = Depends(get_db)
):
    cfg = db.get(ModelConfig, config_id)
    if not cfg:
        raise not_found("模型配置")
    was_default = cfg.is_default
    db.delete(cfg)
    db.flush()
    new_default = None
    if was_default:
        # 删掉的是默认模型：自动把另一个可用模型顶上，避免系统没有默认模型
        nxt = db.scalars(
            select(ModelConfig).where(ModelConfig.status == ModelStatus.ACTIVE).limit(1)
        ).first()
        if nxt is None:
            db.rollback()
            raise bad_request("这是唯一的可用模型，删除后系统将没有默认模型；请先新增或启用其他模型")
        nxt.is_default = True
        new_default = nxt.name
    audit.record(db, action="model.delete", actor=user.id, object_type="model_config", object_id=config_id)
    db.commit()
    return {"deleted": True, "config_id": config_id, "new_default": new_default}


@router.post("/{config_id}/health-check", response_model=HealthCheckOut)
def health_check(
    config_id: str, user: User = Depends(require_admin), db: Session = Depends(get_db)
):
    cfg = db.get(ModelConfig, config_id)
    if not cfg:
        raise not_found("模型配置")
    client = client_from_config(cfg)
    ok, message = client.health()
    cfg.last_check_at = datetime.now(UTC).replace(tzinfo=None)
    cfg.last_check_ok = ok
    cfg.last_check_message = message[:500]
    if not ok:
        cfg.status = ModelStatus.DISABLED
    db.commit()
    return HealthCheckOut(ok=ok, message=message)


@router.get("/providers/meta")
def providers_meta(_: User = Depends(get_current_user)):
    """三类模型源的说明（含魔搭微调模型预留接入位说明）。"""
    return {
        "providers": [
            {
                "key": Provider.OLLAMA,
                "label": "本地 Ollama",
                "hint": "私有化部署，base_url 形如 http://localhost:11434/v1，api_key 任意",
            },
            {
                "key": Provider.MODELSCOPE,
                "label": "魔搭社区微调模型 API",
                "hint": "预留接入位：模型由项目方后续自行训练，以 ModelScope 云服务器 API 提供；"
                "训练上线后配置 base_url / api_key / model 即可生效，无需改动业务代码",
            },
            {
                "key": Provider.CLOUD,
                "label": "云端厂商 API Key",
                "hint": "第三方云端大模型，配置 base_url 与 api_key，服务端代理调用",
            },
        ],
        "default_provider": settings.default_llm_provider,
        "default_model": settings.default_llm_model,
    }
