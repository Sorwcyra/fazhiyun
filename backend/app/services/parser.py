"""文档结构化解析：HTML / PDF / Markdown / TXT。

解析目标（FZY-SRS-001 §5.2）：保留标题层级、条款编号与表格结构；
结构缺失时按段落降级，并将 quality 标记为 degraded。
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass, field

from bs4 import BeautifulSoup

from app.utils import detect_article_no, normalize_whitespace


@dataclass
class ParsedBlock:
    """结构化解析后的最小单元。"""

    text: str
    heading_path: str = ""
    page_no: int | None = None
    article_no: str | None = None


@dataclass
class ParsedDocument:
    title: str = ""
    blocks: list[ParsedBlock] = field(default_factory=list)
    quality: str = "ok"  # ok | degraded


_WS_RE = re.compile(r"\s+")


def _clean(text: str) -> str:
    return _WS_RE.sub(" ", text).strip()


class DocumentParser:
    """按文件类型分派的解析器。"""

    def parse(self, data: bytes, filename: str = "") -> ParsedDocument:
        name = (filename or "").lower()
        if name.endswith(".pdf"):
            return self._parse_pdf(data)
        if name.endswith((".html", ".htm")):
            return self._parse_html(data.decode("utf-8", errors="ignore"))
        if name.endswith((".md", ".markdown")):
            return self._parse_markdown(data.decode("utf-8", errors="ignore"))
        return self._parse_text(data.decode("utf-8", errors="ignore"))

    # ---------------- PDF ----------------
    def _parse_pdf(self, data: bytes) -> ParsedDocument:
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data))
        blocks: list[ParsedBlock] = []
        heading_stack: list[str] = []
        structured = False

        for page_no, page in enumerate(reader.pages, start=1):
            text = page.extract_text() or ""
            for raw_line in text.split("\n"):
                line = _clean(raw_line)
                if not line:
                    continue
                article = detect_article_no(line)
                if article:
                    structured = True
                    blocks.append(
                        ParsedBlock(
                            text=line,
                            heading_path=" / ".join(heading_stack),
                            page_no=page_no,
                            article_no=article,
                        )
                    )
                    continue
                blocks.append(
                    ParsedBlock(text=line, heading_path=" / ".join(heading_stack), page_no=page_no)
                )

        title = ""
        if reader.metadata and reader.metadata.title:
            title = _clean(str(reader.metadata.title))

        # 扫描件/无结构 PDF：按段落降级
        quality = "ok" if structured else "degraded"
        if quality == "degraded":
            blocks = self._fallback_paragraphs(blocks)
        return ParsedDocument(title=title, blocks=blocks, quality=quality)

    # ---------------- HTML ----------------
    def _parse_html(self, html: str) -> ParsedDocument:
        soup = BeautifulSoup(html, "lxml")
        for tag in soup(["script", "style", "noscript", "nav", "footer", "header"]):
            tag.decompose()

        title = _clean(soup.title.get_text()) if soup.title else ""
        blocks: list[ParsedBlock] = []
        heading_stack: list[str] = []
        structured = False

        body = soup.body or soup
        for el in body.find_all(["h1", "h2", "h3", "h4", "h5", "h6", "p", "li", "td", "blockquote"]):
            text = _clean(el.get_text(" "))
            if not text:
                continue
            if el.name.startswith("h") and el.name[1:].isdigit():
                level = int(el.name[1])
                structured = True
                heading_stack = heading_stack[: level - 1]
                heading_stack.append(text)
                blocks.append(ParsedBlock(text=text, heading_path=" / ".join(heading_stack)))
                continue
            if el.name == "td":
                parent_table = el.find_parent("table")
                if parent_table is not None and el.find_parent("table") is not None:
                    text = f"{text}"  # 表格单元格按行文本保留
            article = detect_article_no(text)
            blocks.append(
                ParsedBlock(
                    text=text,
                    heading_path=" / ".join(heading_stack),
                    article_no=article,
                )
            )

        quality = "ok" if structured else "degraded"
        if quality == "degraded":
            blocks = self._fallback_paragraphs(blocks)
        return ParsedDocument(title=title, blocks=blocks, quality=quality)

    # ---------------- Markdown ----------------
    def _parse_markdown(self, md: str) -> ParsedDocument:
        blocks: list[ParsedBlock] = []
        heading_stack: list[str] = []
        structured = False
        title = ""

        for raw in md.split("\n"):
            line = raw.rstrip()
            if not line.strip():
                continue
            m = re.match(r"^(#{1,6})\s+(.*)$", line.strip())
            if m:
                level = len(m.group(1))
                text = _clean(m.group(2))
                if level == 1 and not title:
                    title = text
                structured = True
                heading_stack = heading_stack[: level - 1]
                heading_stack.append(text)
                continue
            text = _clean(line)
            blocks.append(
                ParsedBlock(
                    text=text,
                    heading_path=" / ".join(heading_stack),
                    article_no=detect_article_no(text),
                )
            )

        quality = "ok" if structured else "degraded"
        if quality == "degraded":
            blocks = self._fallback_paragraphs(blocks)
        return ParsedDocument(title=title, blocks=blocks, quality=quality)

    # ---------------- 纯文本 ----------------
    def _parse_text(self, text: str) -> ParsedDocument:
        text = normalize_whitespace(text)
        blocks: list[ParsedBlock] = []
        structured = False
        for para in re.split(r"\n\s*\n", text):
            para = _clean(para)
            if not para:
                continue
            article = detect_article_no(para)
            if article:
                structured = True
            blocks.append(ParsedBlock(text=para, article_no=article))
        quality = "ok" if structured else "degraded"
        return ParsedDocument(blocks=blocks, quality=quality)

    # ---------------- 降级策略 ----------------
    @staticmethod
    def _fallback_paragraphs(blocks: list[ParsedBlock]) -> list[ParsedBlock]:
        """把逐行块合并为段落块（无结构文档的降级处理）。"""
        merged: list[ParsedBlock] = []
        buf: list[str] = []
        for b in blocks:
            buf.append(b.text)
            if len("".join(buf)) >= 300:
                merged.append(ParsedBlock(text="".join(buf)))
                buf = []
        if buf:
            merged.append(ParsedBlock(text="".join(buf)))
        return merged


parser = DocumentParser()
