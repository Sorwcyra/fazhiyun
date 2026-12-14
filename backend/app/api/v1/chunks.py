"""知识块接口：查看切块结果 + 二次编辑（编辑后重新向量化）。

对应 FZY-SRS-001 §5.3「知识切块与入库」与 §5.6「知识库管理」。
关键约束：知识块内容一旦改动，必须同步更新 Qdrant 中的向量与 payload，
否则检索仍会命中旧内容（向量与原文不一致）。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_authorized_kb, get_current_user, get_manageable_kb
from app.core.db import get_db
from app.models import Document, DocumentChunk, User
from app.schemas import ChunkEditResult, ChunkOut, ChunkUpdate
from app.services import audit
from app.services.embedding import embedding_client
from app.services.qa_cache import bump_kb_epoch
from app.services.vector_store import vector_store
from app.utils.errors import bad_request, not_found

router = APIRouter(prefix="/chunks", tags=["chunks"])


def _doc_titles(db: Session, kb_id: str, ids: set[str]) -> dict[str, str]:
    rows = db.query(Document.id, Document.title).filter(Document.kb_id == kb_id, Document.id.in_(ids)).all()
    return {r[0]: r[1] for r in rows}


def _to_out(chunk: DocumentChunk, titles: dict[str, str] | None = None) -> ChunkOut:
    titles = titles or {}
    edited = bool(
        chunk.created_at and chunk.updated_at and chunk.updated_at > chunk.created_at
    )
    return ChunkOut(
        id=chunk.id,
        doc_id=chunk.doc_id,
        content=chunk.content,
        heading_path=chunk.heading_path,
        article_no=chunk.article_no,
        page_no=chunk.page_no,
        seq=chunk.seq,
        quality=chunk.quality,
        status=chunk.status,
        vector_id=chunk.vector_id,
        doc_title=titles.get(chunk.doc_id, ""),
        edited=edited,
        created_at=chunk.created_at,
        updated_at=chunk.updated_at,
    )


@router.get("", response_model=list[ChunkOut])
def list_chunks(
    kb_id: str = Query(...),
    doc_id: str | None = Query(default=None),
    keyword: str | None = Query(default=None, description="按内容关键词过滤"),
    limit: int = Query(default=200, le=1000),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """查看知识库（或指定文档）的切块结果。"""
    get_authorized_kb(kb_id, user, db)
    stmt = select(DocumentChunk).where(DocumentChunk.kb_id == kb_id)
    if doc_id:
        stmt = stmt.where(DocumentChunk.doc_id == doc_id)
    if keyword:
        stmt = stmt.where(DocumentChunk.content.contains(keyword))
    stmt = stmt.order_by(DocumentChunk.doc_id, DocumentChunk.seq).limit(limit)

    rows = db.scalars(stmt).all()
    titles = _doc_titles(db, kb_id, {row.doc_id for row in rows})
    return [_to_out(c, titles) for c in rows]


@router.put("/{chunk_id}", response_model=ChunkEditResult)
def update_chunk(
    chunk_id: str,
    payload: ChunkUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """二次编辑知识块：保存后立即重新向量化并更新向量库。"""
    chunk = db.get(DocumentChunk, chunk_id)
    if not chunk:
        raise not_found("知识块")
    get_manageable_kb(chunk.kb_id, user, db)

    content = payload.content.strip()
    if not content:
        raise bad_request("知识块内容不能为空")

    changed = content != chunk.content
    chunk.content = content
    if payload.heading_path is not None:
        chunk.heading_path = payload.heading_path
    if payload.article_no is not None:
        chunk.article_no = payload.article_no

    reindexed = False
    message = "已保存（内容未变化，无需重新向量化）"
    if changed:
        try:
            vector = embedding_client.embed_texts([content])[0]
            vector_ids = vector_store.upsert_chunks(
                [
                    {
                        "chunk_id": chunk.id,
                        "vector_id": chunk.vector_id or None,
                        "vector": vector,
                        "payload": {
                            "doc_id": chunk.doc_id,
                            "kb_id": chunk.kb_id,
                            "content": content,
                            "heading_path": chunk.heading_path,
                            "article_no": chunk.article_no,
                            "page_no": chunk.page_no,
                            "seq": chunk.seq,
                            "quality": chunk.quality,
                        },
                    }
                ]
            )
            if vector_ids:
                chunk.vector_id = vector_ids[0]
            reindexed = True
            message = "已保存并重新向量化（检索结果即时生效）"
        except Exception as exc:  # noqa: BLE001
            # 向量更新失败：回滚内容，避免"原文改了但向量还是旧的"的不一致
            db.rollback()
            raise bad_request(f"重新向量化失败，内容未保存：{exc}") from exc

    audit.record(
        db,
        action="chunk.update",
        actor=user.id,
        object_type="chunk",
        object_id=chunk.id,
        detail={"kb_id": chunk.kb_id, "reindexed": reindexed},
    )
    db.commit()
    db.refresh(chunk)

    # 知识块内容已变 → 该库问答缓存失效
    bump_kb_epoch(chunk.kb_id)

    titles = _doc_titles(db, chunk.kb_id, {chunk.doc_id})
    return ChunkEditResult(chunk=_to_out(chunk, titles), reindexed=reindexed, message=message)


@router.delete("/{chunk_id}")
def delete_chunk(
    chunk_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    """删除单个知识块（同时清理其向量）。"""
    chunk = db.get(DocumentChunk, chunk_id)
    if not chunk:
        raise not_found("知识块")
    get_manageable_kb(chunk.kb_id, user, db)

    kb_id = chunk.kb_id
    doc = db.get(Document, chunk.doc_id)
    try:
        vector_store.delete_by_vector_ids([chunk.vector_id])
    except Exception:  # noqa: BLE001 —— 向量清理失败不阻断主流程
        pass

    db.delete(chunk)
    if doc and doc.chunk_count > 0:
        doc.chunk_count -= 1
    audit.record(
        db,
        action="chunk.delete",
        actor=user.id,
        object_type="chunk",
        object_id=chunk_id,
        detail={"kb_id": kb_id},
    )
    db.commit()

    # 知识块已删 → 该库问答缓存失效
    bump_kb_epoch(kb_id)
    return {"deleted": True, "chunk_id": chunk_id}
