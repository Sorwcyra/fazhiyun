"""按完整版本导入常用法律。运行 python scripts/import_full_laws.py [--apply]。"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.import_hf_laws import ensure_local, ensure_kb, import_docs, settings
from app.core.db import SessionLocal

KB = "常用法律全文 · 民事劳动与网络权益"
COUNTS = {
    "电子商务法": 89, "消费者权益保护法": 63, "劳动合同法": 98,
    "劳动法": 107, "劳动争议调解仲裁法": 54, "社会保险法": 98,
    "个人信息保护法": 74, "反电信网络诈骗法": 50, "法律援助法": 71,
    "著作权法": 67, "行政处罚法": 86, "民事诉讼法": 306, "民法典": 1260,
}


def prepare(rows):
    docs = []
    for short, count in COUNTS.items():
        title = "中华人民共和国" + short
        versions = [r for r in rows if r["title"] == title]
        date = max(r["filename_date"] for r in versions)
        articles = sorted((r for r in versions if r["filename_date"] == date),
                          key=lambda r: r["article_no"])
        if (len({r["doc_id"] for r in articles}) != 1
                or [r["article_no"] for r in articles] != list(range(1, count + 1))):
            raise ValueError(f"{title} 版本或条号异常")
        lines = [f"# {title} ｜ 数据集版本日期：{date}"]
        prev = None
        for r in articles:
            body = " ".join(r["text"].split())
            if not body.startswith(r["article_no_cn"]) or len(body) <= len(r["article_no_cn"]):
                raise ValueError(r["id"])
            section = " / ".join(filter(None, (r["chapter"], r["section"])))
            if section and section != prev:
                lines.append("## " + section)
            prev = section
            lines.append(body)
        print(title, date, count, flush=True)
        docs.append((title, "\n\n".join(lines)))
    return docs


def verify(db, docs):
    from collections import defaultdict

    from sqlalchemy import select

    from app.models import Document, DocumentChunk, KnowledgeBase
    from app.services.legal_articles import join_parts
    from app.services.vector_store import vector_store

    kb = db.scalars(select(KnowledgeBase).where(KnowledgeBase.name == KB)).one()
    expected = {(title, line.split()[0]): line for title, md in docs
                for line in md.splitlines() if line.startswith("第")}
    groups = defaultdict(list)
    chunks = {}
    rows = db.execute(
        select(DocumentChunk, Document.title).join(Document, Document.id == DocumentChunk.doc_id)
        .where(DocumentChunk.kb_id == kb.id, DocumentChunk.status == "active")
        .order_by(DocumentChunk.seq)
    )
    for row, title in rows:
        groups[title, row.article_no].append(row.content)
        chunks[row.id] = (row.vector_id, row.content, row.seq)
    actual = {key: join_parts(parts) for key, parts in groups.items()}
    if len(expected) != sum(COUNTS.values()) or actual != expected:
        raise ValueError("数据库与源条文不一致，请检查版本、条号、正文和导入日志")
    vectors = vector_store.scroll_by_kb(kb.id, limit=len(chunks) + 1)
    if len(vectors) != len(chunks) or chunks != {
        v["chunk_id"]: (v["vector_id"], v["content"], v["seq"]) for v in vectors
    }:
        raise ValueError("向量库与数据库的文本、序号或 ID 不一致")
    print(f"核验通过：{len(docs)} 部，{len(actual)} 条，{len(vectors)} 个向量")


if __name__ == "__main__":
    import pyarrow.parquet as pq

    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true", help="导入并核验")
    mode.add_argument("--verify", action="store_true", help="只核验已导入的库")
    args = parser.parse_args()
    docs = prepare(pq.read_table(ensure_local("法律")).to_pylist())
    if args.apply or args.verify:
        with SessionLocal() as db:
            if args.apply:
                user = settings.admin_username
                kb = ensure_kb(db, KB, user)
                import_docs(db, kb, user, docs, dry_run=False)
            verify(db, docs)
