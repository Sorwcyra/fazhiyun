"""法律语义切块：以条款为基本单元，超长条款按句窗口滑窗并保留重叠。

对应 FZY-SRS-001 §5.3 与 §6.2「法律语义切块」能力。
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, replace

from langchain_text_splitters import RecursiveCharacterTextSplitter

from app.services.parser import ParsedBlock, ParsedDocument

MAX_CHUNK_CHARS = 800
ARTICLE_CHILD_CHARS = 320
ARTICLE_OVERLAP = 32
CHUNK_OVERLAP = 120
MIN_CHUNK_CHARS = 40


@dataclass
class ChunkDraft:
    text: str
    heading_path: str
    article_no: str | None
    page_no: int | None
    seq: int
    quality: str = "ok"


class LegalChunker:
    """按条款边界切块；超长块走递归字符切分（句末优先）并保留重叠。"""

    def __init__(self) -> None:
        self._splitter = RecursiveCharacterTextSplitter(
            chunk_size=MAX_CHUNK_CHARS,
            chunk_overlap=CHUNK_OVERLAP,
            separators=["\n", "。", "；", "，", " ", ""],
            keep_separator=True,
        )

    def chunk(self, parsed: ParsedDocument) -> list[ChunkDraft]:
        chunks: list[ChunkDraft] = []
        for block in self._group_blocks(parsed):
            for piece in self._pieces(block):
                chunks.append(ChunkDraft(
                    text=piece,
                    heading_path=block.heading_path,
                    article_no=block.article_no,
                    page_no=block.page_no,
                    seq=len(chunks),
                    quality=parsed.quality,
                ))
        return chunks

    @staticmethod
    def _group_blocks(parsed: ParsedDocument) -> Iterator[ParsedBlock]:
        """以新条号为界，后续段落沿用首段的页码和标题。"""
        first = None
        lines: list[str] = []
        for block in parsed.blocks:
            if block.article_no and first is not None:
                yield replace(first, text="\n".join(lines))
                lines.clear()
                first = None
            if first is None:
                first = block
            lines.append(block.text)
        if first is not None:
            yield replace(first, text="\n".join(lines))

    def _pieces(self, block: ParsedBlock) -> Iterator[str]:
        text = block.text.strip()
        if not text:
            return
        if block.article_no and block.article_no.endswith("条"):
            yield from self.article_children(text)
        elif len(text) <= MAX_CHUNK_CHARS:
            yield text
        else:
            # 普通文本的短尾只并入本组，不能跨条号修改上一个块。
            pieces: list[str] = []
            for part in self._splitter.split_text(text):
                part = part.strip()
                if pieces and len(part) < MIN_CHUNK_CHARS:
                    pieces[-1] += "\n" + part
                else:
                    pieces.append(part)
            yield from pieces

    @staticmethod
    def article_children(text: str) -> Iterator[str]:
        """优先沿句末切分，固定重叠长度以便无损拼回原文。"""
        start = 0
        while len(text) - start > ARTICLE_CHILD_CHARS:
            end = start + ARTICLE_CHILD_CHARS
            boundary = max(text.rfind(ch, start + ARTICLE_CHILD_CHARS // 2, end)
                           for ch in "。；\n")
            if boundary >= 0:
                end = boundary + 1
            yield text[start:end]
            start = end - ARTICLE_OVERLAP
        yield text[start:]

chunker = LegalChunker()
