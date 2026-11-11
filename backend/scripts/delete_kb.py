#!/usr/bin/env python3
"""删除知识库及其全部派生数据（UI 没有删库入口，只能靠这个脚本）。

清理范围（按外键依赖顺序）：
    Qdrant 向量 → MinIO 原始文件 → 问答缓存（bump epoch）
    → feedback → chat_messages → chat_sessions
    → processing_jobs → document_chunks → documents → knowledge_bases

用法：
    uv run python scripts/delete_kb.py --list                  # 先看有哪些库
    uv run python scripts/delete_kb.py --name "中国法律条文库"   # 预演（只打印，不删）
    uv run python scripts/delete_kb.py --name "中国法律条文库" --yes   # 真删
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import delete, select  # noqa: E402

from app.core.db import SessionLocal  # noqa: E402
from app.models import (  # noqa: E402
    ChatMessage,
    ChatSession,
    Document,
    DocumentChunk,
    Feedback,
    KnowledgeBase,
    ProcessingJob,
)
from app.services.storage import storage  # noqa: E402
from app.services.vector_store import vector_store  # noqa: E402

log = logging.getLogger("fazhiyun")


def list_kbs(db) -> None:
    rows = db.scalars(select(KnowledgeBase)).all()
    print(f"{'知识库 ID':30}{'名称':24}{'文档':>6}{'块数':>8}")
    print("-" * 70)
    for kb in rows:
        docs = db.scalars(select(Document).where(Document.kb_id == kb.id)).all()
        chunks = sum(d.chunk_count or 0 for d in docs)
        print(f"{kb.id:30}{kb.name[:22]:24}{len(docs):6}{chunks:8}")


def delete_kb(db, kb: KnowledgeBase, apply: bool) -> None:
    doc_ids = [d.id for d in db.scalars(select(Document).where(Document.kb_id == kb.id)).all()]
    session_ids = [s.id for s in db.scalars(select(ChatSession).where(ChatSession.kb_id == kb.id)).all()]
    msg_ids = (
        [m.id for m in db.scalars(select(ChatMessage).where(ChatMessage.session_id.in_(session_ids))).all()]
        if session_ids
        else []
    )
    n_chunks = db.scalar(
        select(DocumentChunk.id).where(DocumentChunk.kb_id == kb.id).limit(1)
    )
    n_chunks = len(db.scalars(select(DocumentChunk.id).where(DocumentChunk.kb_id == kb.id)).all())

    print(f"\n目标知识库：{kb.name}（{kb.id}）")
    print(f"  文档 {len(doc_ids)}｜知识块 {n_chunks}｜会话 {len(session_ids)}｜消息 {len(msg_ids)}")
    if not apply:
        print("  （预演模式，未做任何删除；确认无误后加 --yes）")
        return

    # 1) 向量库
    try:
        vector_store.delete_by_kb(kb.id)
        print("  ✓ 已删除 Qdrant 向量")
    except Exception as exc:  # noqa: BLE001
        print(f"  ⚠️ Qdrant 清理失败（继续）：{exc}")

    # 2) 对象存储原始文件
    removed = 0
    for doc in db.scalars(select(Document).where(Document.kb_id == kb.id)).all():
        if doc.source_ref:
            try:
                storage.delete(doc.source_ref)
                removed += 1
            except Exception:  # noqa: BLE001
                pass
    print(f"  ✓ 已删除 MinIO 文件 {removed} 个")

    # 3) 问答缓存失效
    try:
        from app.services.qa_cache import bump_kb_epoch

        bump_kb_epoch(kb.id)
    except Exception:  # noqa: BLE001
        pass

    # 4) 数据库（按依赖顺序）
    if msg_ids:
        db.execute(delete(Feedback).where(Feedback.message_id.in_(msg_ids)))
        db.execute(delete(ChatMessage).where(ChatMessage.id.in_(msg_ids)))
    if session_ids:
        db.execute(delete(ChatSession).where(ChatSession.id.in_(session_ids)))
    if doc_ids:
        db.execute(delete(ProcessingJob).where(ProcessingJob.doc_id.in_(doc_ids)))
    db.execute(delete(DocumentChunk).where(DocumentChunk.kb_id == kb.id))
    db.execute(delete(Document).where(Document.kb_id == kb.id))
    db.execute(delete(KnowledgeBase).where(KnowledgeBase.id == kb.id))
    db.commit()
    print(f"  ✓ 已删除数据库记录（{kb.name}）")


def main() -> None:
    parser = argparse.ArgumentParser(description="删除知识库及其派生数据")
    parser.add_argument("--list", action="store_true", help="列出所有知识库")
    parser.add_argument("--name", help="知识库名称（精确匹配）")
    parser.add_argument("--id", help="知识库 ID")
    parser.add_argument("--yes", action="store_true", help="确认执行删除（不加则只预演）")
    args = parser.parse_args()

    db = SessionLocal()
    try:
        if args.list or (not args.name and not args.id):
            list_kbs(db)
            return
        kb = None
        if args.id:
            kb = db.get(KnowledgeBase, args.id)
        elif args.name:
            kb = db.scalars(select(KnowledgeBase).where(KnowledgeBase.name == args.name)).first()
        if kb is None:
            raise SystemExit(f"知识库不存在：{args.id or args.name}（--list 查看现有库）")
        delete_kb(db, kb, apply=args.yes)
    finally:
        db.close()


if __name__ == "__main__":
    main()
