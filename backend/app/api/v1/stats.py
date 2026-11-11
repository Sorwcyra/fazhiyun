"""统计接口：管理后台运行与质量指标。"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.api.deps import require_admin
from app.core.db import get_db
from app.models import ChatMessage, ChatSession, Document, DocumentChunk, Feedback, User
from app.schemas import DashboardOut
from app.utils.enums import DocumentStatus

router = APIRouter(prefix="/stats", tags=["stats"])


@router.get("/dashboard", response_model=DashboardOut)
def dashboard(_: User = Depends(require_admin), db: Session = Depends(get_db)):
    docs_total = db.scalar(select(func.count()).select_from(Document)) or 0
    docs_indexed = (
        db.scalar(
            select(func.count()).select_from(Document).where(Document.status == DocumentStatus.INDEXED)
        )
        or 0
    )
    docs_failed = (
        db.scalar(
            select(func.count()).select_from(Document).where(Document.status == DocumentStatus.FAILED)
        )
        or 0
    )
    chunks_total = (
        db.scalar(
            select(func.count()).select_from(DocumentChunk).where(DocumentChunk.status == "active")
        )
        or 0
    )
    sessions_total = db.scalar(select(func.count()).select_from(ChatSession)) or 0
    messages_total = (
        db.scalar(select(func.count()).select_from(ChatMessage).where(ChatMessage.role == "assistant"))
        or 0
    )
    refused = (
        db.scalar(
            select(func.count())
            .select_from(ChatMessage)
            .where(ChatMessage.role == "assistant", ChatMessage.refused.is_(True))
        )
        or 0
    )
    positive = (
        db.scalar(select(func.count()).select_from(Feedback).where(Feedback.rating > 0)) or 0
    )
    negative = (
        db.scalar(select(func.count()).select_from(Feedback).where(Feedback.rating < 0)) or 0
    )

    refusal_rate = round(refused / messages_total, 4) if messages_total else 0.0
    return DashboardOut(
        documents_total=docs_total,
        documents_indexed=docs_indexed,
        documents_failed=docs_failed,
        chunks_total=chunks_total,
        sessions_total=sessions_total,
        messages_total=messages_total,
        refusal_rate=refusal_rate,
        feedback_positive=positive,
        feedback_negative=negative,
        model_costs=[],  # 预留：按模型统计 Token 成本（需接入计费口径）
    )


@router.get("/quality")
def quality(days: int = 7, limit: int = 20, _: User = Depends(require_admin), db: Session = Depends(get_db)):
    """问答质量明细：拒答清单、差评清单、近 N 天趋势（供看板钻取 + 图表）。"""
    from datetime import UTC, datetime, timedelta

    since = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=max(1, min(days, 90)))

    def question_of(msg: ChatMessage) -> str:
        """取该助手回答之前最近的一条用户提问（同一会话内）。"""
        q = db.scalars(
            select(ChatMessage)
            .where(
                ChatMessage.session_id == msg.session_id,
                ChatMessage.role == "user",
                ChatMessage.created_at <= msg.created_at,
            )
            .order_by(ChatMessage.created_at.desc())
            .limit(1)
        ).first()
        return (q.content if q else "")[:200]

    def brief(msg: ChatMessage) -> dict:
        return {
            "message_id": msg.id,
            "session_id": msg.session_id,
            "question": question_of(msg),
            "answer": (msg.content or "")[:160],
            "created_at": msg.created_at.isoformat() if msg.created_at else None,
            "model": msg.model or "",
        }

    # 1) 拒答明细（检索未命中）
    refusals = [
        brief(m)
        for m in db.scalars(
            select(ChatMessage)
            .where(ChatMessage.role == "assistant", ChatMessage.refused.is_(True))
            .order_by(ChatMessage.created_at.desc())
            .limit(limit)
        ).all()
    ]

    # 2) 差评明细（rating < 0）
    negatives = []
    for fb in db.scalars(
        select(Feedback).where(Feedback.rating < 0).order_by(Feedback.created_at.desc()).limit(limit)
    ).all():
        msg = db.get(ChatMessage, fb.message_id)
        if msg is None:
            continue
        item = brief(msg)
        item["comment"] = fb.comment or ""
        item["created_at"] = fb.created_at.isoformat() if fb.created_at else item["created_at"]
        negatives.append(item)

    # 3) 近 N 天趋势
    days_list = [(since + timedelta(days=i)).date() for i in range(days + 1)]
    answers_by_day: dict[str, int] = {}
    refused_by_day: dict[str, int] = {}
    for row in db.execute(
        select(
            func.date(ChatMessage.created_at).label("d"),
            func.count().label("n"),
            func.sum(case((ChatMessage.refused.is_(True), 1), else_=0)).label("r"),
        )
        .where(ChatMessage.role == "assistant", ChatMessage.created_at >= since)
        .group_by("d")
    ).all():
        key = str(row.d)
        answers_by_day[key] = int(row.n or 0)
        refused_by_day[key] = int(row.r or 0)

    pos_by_day: dict[str, int] = {}
    neg_by_day: dict[str, int] = {}
    for row in db.execute(
        select(
            func.date(Feedback.created_at).label("d"),
            func.sum(case((Feedback.rating > 0, 1), else_=0)).label("p"),
            func.sum(case((Feedback.rating < 0, 1), else_=0)).label("n"),
        )
        .where(Feedback.created_at >= since)
        .group_by("d")
    ).all():
        key = str(row.d)
        pos_by_day[key] = int(row.p or 0)
        neg_by_day[key] = int(row.n or 0)

    trend = [
        {
            "date": d.isoformat(),  # YYYY-MM-DD（前端按需截 MM-DD，并补年份）
            "answers": answers_by_day.get(str(d), 0),
            "refused": refused_by_day.get(str(d), 0),
            "positive": pos_by_day.get(str(d), 0),
            "negative": neg_by_day.get(str(d), 0),
        }
        for d in days_list
    ]

    return {
        "refusals": refusals,
        "negatives": negatives,
        "trend": trend,
        "refusal_total": len(refusals),
        "negative_total": len(negatives),
    }


@router.get("/health")
def health():
    """组件连通性检查（不鉴权，供探针使用）。"""
    from app.services.embedding import embedding_client
    from app.services.reranker import reranker
    from app.services.storage import storage
    from app.services.vector_store import vector_store

    results: dict[str, dict] = {}

    emb_ok, emb_msg = embedding_client.health()
    results["embedding"] = {"ok": emb_ok, "message": emb_msg}

    rer_ok, rer_msg = reranker.health()
    results["reranker"] = {"ok": rer_ok, "message": rer_msg}

    try:
        vector_store.ensure_collection()
        results["qdrant"] = {"ok": True, "message": "集合可用"}
    except Exception as exc:  # noqa: BLE001
        results["qdrant"] = {"ok": False, "message": str(exc)}

    try:
        storage.ensure_bucket()
        results["minio"] = {"ok": True, "message": "桶可用"}
    except Exception as exc:  # noqa: BLE001
        results["minio"] = {"ok": False, "message": str(exc)}

    return {"components": results}
