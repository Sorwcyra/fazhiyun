"""问答接口：会话管理 + SSE 流式问答 + 消息历史 + 反馈。

SSE 事件类型（FZY-SRS-001 §8.1）：
  retrieval → citation → message → done / error
"""

from __future__ import annotations

import json
import logging
import time

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_authorized_kb, get_current_user
from app.core.db import SessionLocal, get_db
from app.models import ChatMessage, ChatSession, Feedback, User
from app.schemas import ChatRequest, FeedbackCreate, MessageOut, SessionCreate, SessionOut
from app.services import audit
from app.services.rag import rag_service
from app.utils import new_id
from app.utils.enums import SessionStatus
from app.utils.errors import forbidden, not_found

logger = logging.getLogger("fazhiyun")

router = APIRouter(prefix="/chat", tags=["chat"])


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


@router.post("/sessions", response_model=SessionOut, status_code=201)
def create_session(
    payload: SessionCreate, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    get_authorized_kb(payload.kb_id, user, db)
    session = ChatSession(
        id=new_id("ses"),
        user_id=user.id,
        kb_id=payload.kb_id,
        title=payload.title or "新会话",
        status=SessionStatus.ACTIVE,
    )
    db.add(session)
    db.commit()
    return SessionOut.model_validate(session)


@router.get("/sessions", response_model=list[SessionOut])
def list_sessions(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    stmt = (
        select(ChatSession)
        .where(ChatSession.user_id == user.id)
        .order_by(ChatSession.created_at.desc())
    )
    return [SessionOut.model_validate(s) for s in db.scalars(stmt).all()]


@router.delete("/sessions/{session_id}")
def delete_session(
    session_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    session = db.get(ChatSession, session_id)
    if not session:
        raise not_found("会话")
    if session.user_id != user.id:
        raise forbidden("仅会话所有者可删除会话")
    db.query(ChatMessage).filter(ChatMessage.session_id == session_id).delete()
    db.delete(session)
    audit.record(db, action="session.delete", actor=user.id, object_type="session", object_id=session_id)
    db.commit()
    return {"deleted": True, "session_id": session_id}


@router.get("/sessions/{session_id}/messages", response_model=list[MessageOut])
def list_messages(
    session_id: str,
    limit: int = Query(default=100, le=500),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    session = db.get(ChatSession, session_id)
    if not session:
        raise not_found("会话")
    if session.user_id != user.id:
        raise forbidden("仅会话所有者可查看消息")
    stmt = (
        select(ChatMessage)
        .where(ChatMessage.session_id == session_id)
        .order_by(ChatMessage.created_at.asc())
        .limit(limit)
    )
    msgs = db.scalars(stmt).all()
    # 带上当前用户已提交的反馈，前端重新进入会话时要能回显「已反馈」
    ids = [m.id for m in msgs]
    ratings: dict[str, int] = {}
    if ids:
        for fb in db.scalars(
            select(Feedback).where(Feedback.user_id == user.id, Feedback.message_id.in_(ids))
        ).all():
            ratings[fb.message_id] = fb.rating
    return [
        MessageOut.model_validate(m).model_copy(update={"rating": ratings.get(m.id)}) for m in msgs
    ]


@router.post("/completions")
def completions(
    payload: ChatRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    """发起问答，SSE 流式返回（含检索明细与引用）。"""
    session = db.get(ChatSession, payload.session_id)
    if not session:
        raise not_found("会话")
    if session.user_id != user.id:
        raise forbidden("仅会话所有者可使用该会话")
    get_authorized_kb(session.kb_id, user, db)

    # 多轮上下文：取最近 6 条历史（在落库本轮提问之前取，避免把自己也算进去）。
    # 多轮的价值在于指代消解 —— 「那试用期呢」靠它才知道在问哪部法律。
    history = [
        {"role": m.role, "content": m.content}
        for m in reversed(
            db.scalars(
                select(ChatMessage)
                .where(ChatMessage.session_id == session.id)
                .order_by(ChatMessage.created_at.desc())
                .limit(6)
            ).all()
        )
        if m.role in ("user", "assistant")
    ]

    # 落库用户提问
    db.add(
        ChatMessage(
            id=new_id("msg"),
            session_id=session.id,
            role="user",
            content=payload.question,
        )
    )
    if session.title in ("", "新会话"):
        session.title = payload.question[:60]
    db.commit()

    session_id = session.id
    kb_id = session.kb_id
    model_config_id = payload.model_config_id or session.model_config_id

    def _persist_answer(sdb: Session, session_id: str, done: dict, parts: list[str]) -> str | None:
        """落库助手回答，返回 message_id（前端要靠它提交反馈）。

        必须**先落库再发 done 事件**：早先把落库放在 finally 里，done 已经推给前端了，
        前端拿不到 message_id，反馈按钮就永远不显示（只有重开历史会话才有）。
        """
        try:
            answer = done.get("answer") or "".join(parts)
            if not answer:
                return None
            msg_id = new_id("msg")
            sdb.add(
                ChatMessage(
                    id=msg_id,
                    session_id=session_id,
                    role="assistant",
                    content=answer,
                    citations=done.get("citations") or [],
                    model=done.get("model", ""),
                    latency_ms=done.get("latency_ms"),
                    token_usage=done.get("token_usage"),
                    refused=bool(done.get("refused")),
                )
            )
            sdb.commit()
            return msg_id
        except Exception:  # noqa: BLE001
            sdb.rollback()
            logger.exception("助手消息落库失败")
            return None

    def event_stream():
        sdb: Session = SessionLocal()
        answer_parts: list[str] = []
        done_data: dict = {}
        persisted = False
        try:
            stream = rag_service.answer_stream(
                sdb,
                question=payload.question,
                kb_id=kb_id,
                model_config_id=model_config_id,
                top_n=payload.top_n,
                score_threshold=payload.score_threshold,
                history=history,
                bypass_cache=payload.bypass_cache,
            )
            for ev in stream:
                if ev["event"] == "message":
                    answer_parts.append(ev["data"].get("delta", ""))
                    yield _sse(ev["event"], ev["data"])
                elif ev["event"] == "done":
                    done_data = ev["data"]
                    msg_id = _persist_answer(sdb, session_id, done_data, answer_parts)
                    persisted = msg_id is not None
                    payload_done = dict(done_data)
                    if msg_id:
                        payload_done["message_id"] = msg_id
                    yield _sse("done", payload_done)
                else:
                    yield _sse(ev["event"], ev["data"])
        except Exception as exc:  # noqa: BLE001
            yield _sse("error", {"message": f"服务异常：{exc}"})
        finally:
            # 兜底：done 没走到（如中途异常）但已有部分答案时也落库，避免丢记录
            if not persisted:
                _persist_answer(sdb, session_id, done_data, answer_parts)
            sdb.close()

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"},
    )


@router.post("/messages/{message_id}/feedback", status_code=201)
def submit_feedback(
    message_id: str,
    payload: FeedbackCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    msg = db.get(ChatMessage, message_id)
    if not msg:
        raise not_found("消息")
    session = db.get(ChatSession, msg.session_id)
    if not session or session.user_id != user.id:
        raise forbidden("仅会话所有者可反馈")

    fb = db.scalars(
        select(Feedback).where(Feedback.message_id == message_id, Feedback.user_id == user.id)
    ).first()
    if fb is None:
        fb = Feedback(
            id=new_id("fb"),
            message_id=message_id,
            user_id=user.id,
            rating=payload.rating,
            comment=payload.comment,
            chunk_id=payload.chunk_id,
        )
        db.add(fb)
    else:
        # 同一用户对同一条消息只保留一条反馈：重复点击是「改评价」，不是「再投一票」
        fb.rating = payload.rating
        fb.comment = payload.comment
        fb.chunk_id = payload.chunk_id
    db.commit()
    db.refresh(fb)
    return {"ok": True, "feedback_id": fb.id, "rating": fb.rating, "timestamp": time.time()}
