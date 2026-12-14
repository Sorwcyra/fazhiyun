"""Import the pinned, offline legal snapshot into separate MySQL full-text KBs."""

import argparse
import hashlib
import io
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pyarrow.parquet as pq
from sqlalchemy import func, insert, select

from app.core.db import SessionLocal
from app.models import Document, DocumentChunk, KnowledgeBase, User
from app.services.keyword_index import keyword_index
from app.services.qa_cache import bump_kb_epoch
from app.services.rag import REPEALED_LAWS
from app.services.storage import storage
from app.utils.enums import Role

ROOT = Path(__file__).resolve().parents[2] / "corpus"
GROUPS = {
    "national": ("全国法律法规与司法解释", ["法律", "行政法规", "司法解释", "监察法规"]),
    "local": ("地方性法规", ["地方法规"]),
}


def source(category):
    spec = json.loads((ROOT / "manifest.json").read_text(encoding="utf8"))[category]
    raw = b"".join((ROOT / part).read_bytes() for part in spec["parts"])
    if hashlib.sha256(raw).hexdigest() != spec["sha256"]:
        raise ValueError(f"{category} 校验失败")
    data = pq.ParquetFile(io.BytesIO(raw))
    if data.metadata.num_rows != spec["rows"]:
        raise ValueError("行数不一致")
    return data


def documents(category):
    data = source(category)
    latest = {}
    columns = ["title", "jurisdiction", "filename_date", "doc_id", "status"]
    for batch in data.iter_batches(batch_size=8192, columns=columns):
        for row in batch.to_pylist():
            if row["status"] != "有效" or row["title"] in REPEALED_LAWS:
                continue
            key = row["title"], row["jurisdiction"]
            version = row["filename_date"] or "", row["doc_id"]
            latest[key] = max(latest.get(key, version), version)
    chosen = {doc for _, doc in latest.values()}
    current = None
    seen = set()
    group = []
    for batch in data.iter_batches(batch_size=4096):
        for row in batch.to_pylist():
            doc = row["doc_id"]
            if doc not in chosen or row["status"] != "有效":
                continue
            if current != doc:
                if group:
                    yield group
                if doc in seen:
                    raise ValueError(f"非连续文档 {doc}")
                seen.add(doc)
                current, group = doc, []
            group.append(row)
    if group:
        yield group
    if seen != chosen:
        raise ValueError("缺失选中文档")


def convert(rows, kb, owner):
    first = rows[0]
    title = first["title"]
    category = first["category"]
    doc_id = "law_" + hashlib.sha256((category + first["doc_id"]).encode()).hexdigest()[:28]
    path = f"corpus/{kb}/{doc_id}.md"
    chunks = []
    body = [f"# {title}"]
    seen = set()
    for row in rows:
        article = row["article_no_cn"]
        content = row["text"].strip()
        if not content or (article, content) in seen:
            continue
        seen.add((article, content))
        body.append(content)
        heading = " ｜ ".join(
            filter(None, [title, category, row["jurisdiction"], row["filename_date"], row["chapter"], row["section"]])
        )
        seq = len(chunks)
        chunks.append(
            dict(
                id=f"{doc_id}_{seq:05}",
                kb_id=kb,
                doc_id=doc_id,
                content=content,
                seq=seq,
                heading_path=heading[:512],
                article_no=article,
                vector_id="",
            )
        )
    doc = dict(
        id=doc_id, kb_id=kb, title=title, created_by=owner, source_ref=path, status="indexed", chunk_count=len(chunks)
    )
    return doc, chunks, "\n\n".join(body).encode()


def upload(item):
    storage.put_bytes(item[0]["source_ref"], item[2], "text/markdown; charset=utf-8")


def flush(db, pool, pending):
    if not pending:
        return
    list(pool.map(upload, pending))
    db.execute(insert(Document), [doc for doc, _, _ in pending])
    db.execute(insert(DocumentChunk), [c for _, chunks, _ in pending for c in chunks])
    db.commit()
    pending.clear()


def build(group, apply):
    name, categories = GROUPS[group]
    kb_id = "kb_snapshot_" + group + "_11be732f"
    with SessionLocal() as db, ThreadPoolExecutor(max_workers=6) as pool:
        owner = ""
        existing = {}
        if apply:
            if not keyword_index.ensure_index(blocking=True):
                raise RuntimeError("MySQL 全文索引不可用")
            storage.ensure_bucket()
            owner = db.scalars(select(User.id).where(User._role == Role.SYS_ADMIN)).first()
            if not owner:
                raise RuntimeError("缺少管理员")
            kb = db.get(KnowledgeBase, kb_id)
            if not kb:
                kb = KnowledgeBase(
                    id=kb_id,
                    name=name + " · 2026-08 快照",
                    owner_id=owner,
                    description="数据集版本 11be732f，依照来源标注筛选。按条号及全文检索，使用前核对最新正式文本。",
                )
                db.add(kb)
                db.commit()
            if kb.owner_id != owner:
                raise RuntimeError("快照库归属不一致")
            existing = dict(db.execute(select(Document.id, Document.chunk_count).where(Document.kb_id == kb_id)).all())
        pending = []
        expected = {}
        for category in categories:
            for rows in documents(category):
                item = convert(rows, kb_id, owner)
                doc = item[0]
                if doc["id"] in expected:
                    raise ValueError("重复文档")
                expected[doc["id"]] = doc["chunk_count"]
                if apply and doc["id"] not in existing:
                    pending.append(item)
                if len(pending) >= 64:
                    flush(db, pool, pending)
                if len(expected) % 512 == 0:
                    print(group, len(expected), sum(expected.values()), flush=True)
            print(category, "累计", len(expected), sum(expected.values()), flush=True)
        if apply:
            flush(db, pool, pending)
            actual = dict(
                db.execute(
                    select(DocumentChunk.doc_id, func.count())
                    .where(DocumentChunk.kb_id == kb_id, DocumentChunk.status == "active")
                    .group_by(DocumentChunk.doc_id)
                ).all()
            )
            if actual != expected:
                raise RuntimeError("按文档核对条数失败")
            kb.visibility = "shared"
            db.commit()
            bump_kb_epoch(kb_id)
            print(kb_id, "verified", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--group", choices=GROUPS)
    args = parser.parse_args()
    for group in [args.group] if args.group else GROUPS:
        build(group, args.apply)
