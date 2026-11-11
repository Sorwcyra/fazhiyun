"""知识库接口：创建、列表、知识块查看、索引重建。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_authorized_kb, get_current_user, get_manageable_kb
from app.core.db import get_db
from app.models import DocumentChunk, KnowledgeBase, User
from app.schemas import ChunkOut, KnowledgeBaseCreate, KnowledgeBaseOut
from app.services import audit
from app.services.qa_cache import bump_kb_epoch
from app.services.vector_store import vector_store
from app.utils import new_id
from app.utils.enums import ChunkStatus, DocumentStatus, Role

router = APIRouter(prefix="/knowledge-bases", tags=["knowledge-bases"])


@router.get("", response_model=list[KnowledgeBaseOut])
def list_kbs(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    stmt = select(KnowledgeBase).order_by(KnowledgeBase.created_at.desc())
    rows = db.scalars(stmt).all()
    visible = [
        kb
        for kb in rows
        if kb.visibility == "shared"
        or kb.owner_id == user.id
        or user.role in (Role.KB_ADMIN, Role.SYS_ADMIN)
    ]
    return [KnowledgeBaseOut.model_validate(kb) for kb in visible]


@router.post("", response_model=KnowledgeBaseOut, status_code=201)
def create_kb(
    payload: KnowledgeBaseCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    kb = KnowledgeBase(
        id=new_id("kb"),
        name=payload.name,
        description=payload.description,
        owner_id=user.id,
        visibility=payload.visibility if payload.visibility in {"private", "shared"} else "private",
    )
    db.add(kb)
    audit.record(db, action="kb.create", actor=user.id, object_type="kb", object_id=kb.id)
    db.commit()
    return KnowledgeBaseOut.model_validate(kb)


@router.get("/{kb_id}/chunks", response_model=list[ChunkOut])
def list_chunks(
    kb_id: str,
    doc_id: str | None = Query(default=None),
    limit: int = Query(default=50, le=200),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    get_authorized_kb(kb_id, user, db)
    stmt = select(DocumentChunk).where(
        DocumentChunk.kb_id == kb_id, DocumentChunk.status == ChunkStatus.ACTIVE
    )
    if doc_id:
        stmt = stmt.where(DocumentChunk.doc_id == doc_id)
    stmt = stmt.order_by(DocumentChunk.doc_id, DocumentChunk.seq).limit(limit)
    return [ChunkOut.model_validate(c) for c in db.scalars(stmt).all()]


@router.post("/{kb_id}/reindex")
def reindex_kb(
    kb_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """重建知识库索引：清空向量后按文档重新投递处理任务。"""
    from app.models import Document
    from app.services.queue import enqueue_document

    kb = get_manageable_kb(kb_id, user, db)
    kb.status = "maintaining"
    db.commit()

    vector_store.delete_by_kb(kb_id)
    docs = db.scalars(select(Document).where(Document.kb_id == kb_id)).all()
    for doc in docs:
        doc.status = DocumentStatus.UPLOADED
        doc.error = None
    db.commit()
    for doc in docs:
        enqueue_document(doc.id)

    kb.status = "active"
    audit.record(db, action="kb.reindex", actor=user.id, object_type="kb", object_id=kb_id)
    db.commit()
    # 向量已清空重建 → 该库问答缓存立即失效
    bump_kb_epoch(kb_id)
    return {"kb_id": kb_id, "documents": len(docs), "status": "reindex_enqueued"}
