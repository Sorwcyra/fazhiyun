"""审计：记录关键操作（模型切换、删除、导出等）。"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.models import AuditEvent


def record(
    db: Session,
    action: str,
    actor: str = "",
    object_type: str = "",
    object_id: str = "",
    trace_id: str = "",
    detail: dict | None = None,
) -> None:
    db.add(
        AuditEvent(
            actor=actor,
            action=action,
            object_type=object_type,
            object_id=object_id,
            trace_id=trace_id,
            detail=detail or {},
        )
    )
