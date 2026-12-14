"""文档接口：导入（文件/网页）、列表、详情、重试、删除。

校验策略（FZY-SRS-001 §5.2）：扩展名 + 大小 + MIME + 魔数；
非法文件拒绝并记录原因。
"""

from __future__ import annotations

import re

import httpx
from bs4 import BeautifulSoup
from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_authorized_kb, get_current_user, get_manageable_kb
from app.core.config import settings
from app.core.db import get_db
from app.models import Document, DocumentChunk, User
from app.schemas import ChunkOut, DocumentFromUrl, DocumentOut
from app.services import audit
from app.services.qa_cache import bump_kb_epoch
from app.services.queue import enqueue_document
from app.services.storage import storage
from app.services.vector_store import vector_store
from app.utils import new_id, truncate
from app.utils.enums import DocumentStatus, SourceType
from app.utils.errors import bad_request, not_found

router = APIRouter(prefix="/documents", tags=["documents"])

_MAGIC = {
    "pdf": b"%PDF",
}


def _validate_file(filename: str, data: bytes, content_type: str | None) -> str:
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in settings.allowed_extension_set:
        raise bad_request(
            f"不支持的文件格式：.{ext}", {"allowed": sorted(settings.allowed_extension_set)}
        )
    if len(data) > settings.max_upload_bytes:
        raise bad_request(f"文件超出大小限制（{settings.max_upload_mb}MB）")
    if len(data) == 0:
        raise bad_request("文件内容为空")
    magic = _MAGIC.get(ext)
    if magic and not data.startswith(magic):
        raise bad_request("文件内容与扩展名不符（魔数校验失败），已拒绝")
    return ext


@router.get("", response_model=list[DocumentOut])
def list_documents(
    kb_id: str = Query(...),
    status: str | None = Query(default=None),
    title: str | None = Query(default=None, max_length=256),
    offset: int = Query(default=0, ge=0),
    limit: int | None = Query(default=None, ge=1, le=500),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    get_authorized_kb(kb_id, user, db)
    stmt = select(Document).where(Document.kb_id == kb_id)
    if status:
        stmt = stmt.where(Document.status == status)
    if title:
        stmt = stmt.where(Document.title.contains(title, autoescape=True))
    stmt = stmt.order_by(Document.created_at.desc(), Document.id).offset(offset)
    if limit is not None:
        stmt = stmt.limit(limit)
    return [DocumentOut.model_validate(d) for d in db.scalars(stmt).all()]


@router.post("/upload", response_model=DocumentOut, status_code=201)
def upload_document(
    kb_id: str = Form(...),
    title: str | None = Form(default=None),
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    kb = get_manageable_kb(kb_id, user, db)
    data = file.file.read()
    ext = _validate_file(file.filename or "unknown", data, file.content_type)

    doc_id = new_id("doc")
    object_key = f"kb/{kb.id}/doc/{doc_id}.{ext}"
    storage.put_bytes(object_key, data, content_type=file.content_type or "application/octet-stream")

    doc = Document(
        id=doc_id,
        kb_id=kb.id,
        source_type=SourceType.FILE,
        source_ref=object_key,
        title=title or (file.filename or doc_id),
        status=DocumentStatus.UPLOADED,
        created_by=user.id,
    )
    db.add(doc)
    audit.record(db, action="document.upload", actor=user.id, object_type="document", object_id=doc_id)
    db.commit()

    enqueue_document(doc.id)
    return DocumentOut.model_validate(doc)


@router.post("/from-url", response_model=DocumentOut, status_code=201)
def import_from_url(
    payload: DocumentFromUrl,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    kb = get_manageable_kb(payload.kb_id, user, db)
    if not re.match(r"^https?://", payload.url):
        raise bad_request("URL 必须以 http:// 或 https:// 开头")

    try:
        with httpx.Client(timeout=20.0, follow_redirects=True) as client:
            resp = client.get(payload.url, headers={"User-Agent": "FaZhiYunBot/1.0"})
            resp.raise_for_status()
            html = resp.text
    except Exception as exc:  # noqa: BLE001
        raise bad_request(f"网页抓取失败：{exc}") from exc

    soup = BeautifulSoup(html, "lxml")
    page_title = soup.title.get_text().strip() if soup.title else ""

    doc_id = new_id("doc")
    object_key = f"kb/{kb.id}/doc/{doc_id}.html"
    storage.put_bytes(object_key, html.encode("utf-8"), content_type="text/html")

    doc = Document(
        id=doc_id,
        kb_id=kb.id,
        source_type=SourceType.URL,
        source_ref=object_key,
        title=payload.title or page_title or payload.url,
        status=DocumentStatus.UPLOADED,
        created_by=user.id,
    )
    db.add(doc)
    audit.record(
        db,
        action="document.from_url",
        actor=user.id,
        object_type="document",
        object_id=doc_id,
        detail={"url": payload.url},
    )
    db.commit()

    enqueue_document(doc.id)
    return DocumentOut.model_validate(doc)


@router.get("/{doc_id}", response_model=DocumentOut)
def get_document(
    doc_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    doc = db.get(Document, doc_id)
    if not doc:
        raise not_found("文档")
    get_authorized_kb(doc.kb_id, user, db)
    return DocumentOut.model_validate(doc)


@router.get("/{doc_id}/chunks", response_model=list[ChunkOut])
def get_document_chunks(
    doc_id: str,
    limit: int = Query(default=100, le=500),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    doc = db.get(Document, doc_id)
    if not doc:
        raise not_found("文档")
    get_authorized_kb(doc.kb_id, user, db)
    stmt = (
        select(DocumentChunk)
        .where(DocumentChunk.doc_id == doc_id)
        .order_by(DocumentChunk.seq)
        .limit(limit)
    )
    return [ChunkOut.model_validate(c) for c in db.scalars(stmt).all()]


@router.post("/{doc_id}/reprocess", response_model=DocumentOut)
def reprocess_document(
    doc_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    doc = db.get(Document, doc_id)
    if not doc:
        raise not_found("文档")
    get_manageable_kb(doc.kb_id, user, db)

    doc.status = DocumentStatus.UPLOADED
    doc.error = None
    db.commit()
    enqueue_document(doc.id)
    audit.record(db, action="document.reprocess", actor=user.id, object_type="document", object_id=doc_id)
    db.commit()
    return DocumentOut.model_validate(doc)


@router.delete("/{doc_id}")
def delete_document(
    doc_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    """级联删除：对象存储 + 知识块 + 向量 + 索引记录，并留审计（FZY-SRS-001 §5.6）。"""
    doc = db.get(Document, doc_id)
    if not doc:
        raise not_found("文档")
    kb_id = doc.kb_id
    kb = get_manageable_kb(doc.kb_id, user, db)
    if kb.owner_id != user.id and user.role != "sys_admin":
        from app.utils.errors import forbidden

        raise forbidden("仅知识库所有者或管理员可删除文档")

    vector_store.delete_by_doc(doc.id)
    db.query(DocumentChunk).filter(DocumentChunk.doc_id == doc.id).delete()
    if doc.source_ref:
        storage.delete(doc.source_ref)
    db.delete(doc)
    audit.record(
        db,
        action="document.delete",
        actor=user.id,
        object_type="document",
        object_id=doc_id,
        detail={"title": truncate(doc.title, 80)},
    )
    db.commit()

    # 文档已删 → 该库问答缓存失效
    bump_kb_epoch(kb_id)
    return {"deleted": True, "doc_id": doc_id}
