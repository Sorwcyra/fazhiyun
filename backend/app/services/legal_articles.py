"""按法律标题和条号定位原文，按文档顺序恢复被切开的长条文。"""

from __future__ import annotations

import logging
import re

from sqlalchemy import select, tuple_
from sqlalchemy.exc import SQLAlchemyError

from app.core.db import SessionLocal
from app.models import Document
from app.models import DocumentChunk as Chunk
from app.services.chunker import ARTICLE_OVERLAP

logger = logging.getLogger("fazhiyun")
ARTICLE = re.compile(r"第\s*([零〇一二三四五六七八九十百千0-9]+)\s*条(?!之)")
DIGITS = "零一二三四五六七八九"


def chinese(n: int) -> str:
    if not 0 <= n <= 9999:
        raise ValueError(n)
    if n < 10:
        return DIGITS[n]
    for unit, name in ((1000, "千"), (100, "百"), (10, "十")):
        if n >= unit:
            head, tail = divmod(n, unit)
            result = ("" if 10 <= n < 20 else DIGITS[head]) + name
            if tail:
                result += "零" if tail < unit // 10 else ""
                result += "一" if 10 <= tail < 20 else ""
                result += chinese(tail)
            return result
    raise ValueError(n)


def article_forms(raw: str) -> tuple[str, ...]:
    raw = raw.replace("〇", "零")
    if raw.isdecimal():
        if len(raw) > 4:
            return ()
        n = int(raw)
    else:
        n = digit = 0
        for char in raw:
            if char in DIGITS:
                digit = DIGITS.index(char)
            elif char in "十百千":
                n += (digit or 1) * 10 ** ("十百千".index(char) + 1)
                digit = 0
            else:
                return ()
        n += digit
        if n > 9999 or chinese(n) != raw:
            return ()
    return (f"第{chinese(n)}条", f"第{n}条") if n else ()


def named_law(prefix: str, title: str) -> bool:
    short = title.strip("《》").removeprefix("中华人民共和国")
    if not short:
        return False
    prefix = prefix.rstrip()
    if prefix.endswith("》"):
        return prefix.split("《")[-1][:-1].removeprefix("中华人民共和国") == short
    return prefix.endswith(short)


def exact_article(query: str, kb_id: str) -> Chunk | None:
    matches = list(ARTICLE.finditer(query))
    if len(matches) != 1 or not (forms := article_forms(matches[0][1])):
        return None
    prefix = query[: matches[0].start()].strip()
    if not prefix:
        return None
    try:
        with SessionLocal() as db:
            # Filter short title rows before reading potentially thousands of same-number articles.
            doc_ids = [
                doc_id
                for doc_id, title in db.execute(select(Document.id, Document.title).where(Document.kb_id == kb_id))
                if named_law(prefix, title)
            ]
            if not doc_ids:
                return None
            rows = db.execute(
                select(Chunk, Document.title)
                .join(Document, Document.id == Chunk.doc_id)
                .where(
                    Chunk.kb_id == kb_id,
                    Document.kb_id == kb_id,
                    Chunk.status == "active",
                    Chunk.doc_id.in_(doc_ids),
                    Chunk.article_no.in_(forms),
                )
                .order_by(Chunk.seq)
            ).all()
    except SQLAlchemyError:
        logger.warning("条号检索不可用，回退混合检索", exc_info=True)
        return None
    hits = [(c, title) for c, title in rows if named_law(prefix, title)]
    if not hits:
        return None
    longest = max(len(t.removeprefix("中华人民共和国")) for _, t in hits)
    hits = [c for c, t in hits if len(t.removeprefix("中华人民共和国")) == longest]
    if len({c.doc_id for c in hits}) != 1:
        return None
    return hits[0]


def join_parts(parts: list[str]) -> str:
    result = parts[0]
    for part in parts[1:]:
        if result[-ARTICLE_OVERLAP:] == part[:ARTICLE_OVERLAP] and len(part) >= ARTICLE_OVERLAP:
            result += part[ARTICLE_OVERLAP:]
            continue
        # 兼容旧版可变重叠窗口。
        for size in range(min(120, len(result), len(part)), 1, -1):
            if result.endswith(part[:size]):
                result += part[size:]
                break
        else:
            result += "\n" + part
    return result


def expand_articles(candidates, kb_id: str):
    keys = {
        (c.doc_id, c.article_no) for c in candidates if c.doc_id and c.article_no and ARTICLE.fullmatch(c.article_no)
    }
    if not keys:
        return candidates
    try:
        with SessionLocal() as db:
            rows = db.scalars(
                select(Chunk)
                .where(Chunk.kb_id == kb_id, Chunk.status == "active", tuple_(Chunk.doc_id, Chunk.article_no).in_(keys))
                .order_by(Chunk.seq)
            ).all()
    except SQLAlchemyError:
        logger.warning("完整条文读取失败，保留检索片段", exc_info=True)
        return candidates
    groups = {}
    for row in rows:
        groups.setdefault((row.doc_id, row.article_no), []).append(row)
    result = []
    seen = set()
    for c in candidates:
        key = (c.doc_id, c.article_no)
        if key in seen:
            continue
        group = groups.get(key, [])
        if any(row.id == c.chunk_id for row in group):
            seen.add(key)
            c.content = join_parts([row.content for row in group])
            if len(group) > 1:
                c.sources.append("parent")
        result.append(c)
    return result
