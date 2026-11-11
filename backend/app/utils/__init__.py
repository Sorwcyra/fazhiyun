"""ID 与通用小工具。"""

from __future__ import annotations

import re
import uuid


def new_id(prefix: str = "") -> str:
    """生成带前缀的短 ID。"""
    raw = uuid.uuid4().hex
    return f"{prefix}_{raw[:20]}" if prefix else raw


_ARTICLE_RE = re.compile(r"^第\s*([一二三四五六七八九十百千零〇\d]+)\s*(条|章|节|款)")


def detect_article_no(line: str) -> str | None:
    """识别条款编号（第X条 / 第X章 / 第X节），用于法律语义切块。"""
    m = _ARTICLE_RE.match(line.strip())
    if not m:
        return None
    return f"第{m.group(1)}{m.group(2)}"


def normalize_whitespace(text: str) -> str:
    text = text.replace("\u3000", " ").replace("\xa0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def truncate(text: str, limit: int = 120) -> str:
    text = text.strip().replace("\n", " ")
    return text if len(text) <= limit else text[: limit - 1] + "…"
