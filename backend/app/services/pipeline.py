"""文档处理流水线：解析 → 切块 → 向量化 → 入库。

由 Celery Worker（生产）或后台线程（开发兜底）调用；
状态流转严格按 FZY-SRS-001 §3.2 推进，任一环节失败置 failed 并记录原因。
"""

from __future__ import annotations

from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.core.db import SessionLocal
from app.models import Document, DocumentChunk, ProcessingJob
from app.services.chunker import chunker
from app.services.embedding import embedding_client
from app.services.parser import parser
from app.services.qa_cache import bump_kb_epoch
from app.services.storage import storage
from app.services.vector_store import vector_store
from app.utils import new_id
from app.utils.enums import ChunkStatus, DocumentStatus, JobStatus

# 失败后不自动重投：重投由 POST /documents/{id}/reprocess 显式触发。
# 之前这里有个 MAX_RETRY=3，但每个任务都是新建 ProcessingJob、retry_count 从 0 起算，
# 那个 min(+1, 3) 永远等于 1 —— 上限从来没生效过，属于看着有、实际没有的保护。


def process_document_by_id(doc_id: str) -> None:
    """独立会话入口（供 Worker / 线程调用）。"""
    db = SessionLocal()
    try:
        process_document(db, doc_id)
    finally:
        db.close()


def process_document(db: Session, doc_id: str) -> None:
    doc = db.get(Document, doc_id)
    if not doc:
        return

    # 处理前先记下是否已有内容：用来判断这是首次入库还是重新索引。
    # 之前这里写的是 `doc.version = doc.version`（空操作），版本号永远停在 1。
    was_indexed = (doc.chunk_count or 0) > 0
    attempt_no = db.query(ProcessingJob).filter(ProcessingJob.doc_id == doc_id).count() + 1

    job = ProcessingJob(
        id=new_id("job"),
        doc_id=doc_id,
        stage=DocumentStatus.PARSING,
        status=JobStatus.RUNNING,
        retry_count=attempt_no,
    )
    db.add(job)
    db.commit()

    try:
        # 1) 解析
        _set_status(db, doc, DocumentStatus.PARSING)
        raw = storage.get_bytes(doc.source_ref)
        parsed = parser.parse(raw, filename=doc.source_ref)
        if not doc.title:
            doc.title = parsed.title or doc.source_ref.rsplit("/", 1)[-1]
        doc.quality = parsed.quality
        _set_status(db, doc, DocumentStatus.PARSED)

        # 2) 切块
        _set_status(db, doc, DocumentStatus.CHUNKING)
        drafts = chunker.chunk(parsed)
        if not drafts:
            raise ValueError("解析结果为空，未生成任何知识块")

        # 3) 向量化
        _set_status(db, doc, DocumentStatus.EMBEDDING)
        vectors = embedding_client.embed_texts([d.text for d in drafts])
        if len(vectors) != len(drafts):
            raise ValueError("向量数量与知识块数量不一致")

        # 4) 入库（先清理本文档旧数据，保证不新旧混合检索）
        vector_store.delete_by_doc(doc.id)
        db.execute(delete(DocumentChunk).where(DocumentChunk.doc_id == doc.id))
        db.commit()

        points = []
        chunk_rows: list[DocumentChunk] = []
        for draft, vec in zip(drafts, vectors, strict=False):
            chunk_id = new_id("chk")
            points.append(
                {
                    "chunk_id": chunk_id,
                    "vector": vec,
                    "payload": {
                        "doc_id": doc.id,
                        "kb_id": doc.kb_id,
                        "content": draft.text,
                        "heading_path": draft.heading_path,
                        "article_no": draft.article_no,
                        "page_no": draft.page_no,
                        "seq": draft.seq,
                        "quality": draft.quality,
                    },
                }
            )
            chunk_rows.append(
                DocumentChunk(
                    id=chunk_id,
                    doc_id=doc.id,
                    kb_id=doc.kb_id,
                    content=draft.text,
                    heading_path=draft.heading_path,
                    article_no=draft.article_no,
                    page_no=draft.page_no,
                    seq=draft.seq,
                    quality=draft.quality,
                    status=ChunkStatus.ACTIVE,
                )
            )

        vector_ids = vector_store.upsert_chunks(points)
        for row, vid in zip(chunk_rows, vector_ids, strict=False):
            row.vector_id = vid
        db.add_all(chunk_rows)

        doc.chunk_count = len(chunk_rows)
        if was_indexed:
            doc.version += 1
        _set_status(db, doc, DocumentStatus.INDEXED)

        job.stage = DocumentStatus.INDEXED
        job.status = JobStatus.SUCCEEDED
        db.commit()
        # 知识库内容已变 → 让该库的问答缓存自然失效（见 qa_cache 的 epoch 策略）
        bump_kb_epoch(doc.kb_id)
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        doc = db.get(Document, doc_id)
        if doc:
            doc.status = DocumentStatus.FAILED
            doc.error = str(exc)[:2000]
        job.status = JobStatus.FAILED
        job.error = str(exc)[:2000]
        db.commit()


def _set_status(db: Session, doc: Document, status: str) -> None:
    doc.status = status
    doc.error = None
    db.commit()
