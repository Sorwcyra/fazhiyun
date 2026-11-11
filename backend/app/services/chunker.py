"""法律语义切块：以条款为基本单元，超长条款按句窗口滑窗并保留重叠。

对应 FZY-SRS-001 §5.3 与 §6.2「法律语义切块」能力。
"""

from __future__ import annotations

from dataclasses import dataclass

from langchain_text_splitters import RecursiveCharacterTextSplitter

from app.services.parser import ParsedBlock, ParsedDocument

MAX_CHUNK_CHARS = 800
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
        # 1) 先按条款编号聚合：遇到新的条款编号即开新块
        grouped: list[ParsedBlock] = []
        buffer: list[str] = []
        current: ParsedBlock | None = None

        for block in parsed.blocks:
            if block.article_no:
                if current is not None and buffer:
                    grouped.append(self._flush(current, buffer))
                current = block
                buffer = [block.text]
            else:
                if current is None:
                    current = block
                buffer.append(block.text)

        if current is not None and buffer:
            grouped.append(self._flush(current, buffer))

        # 2) 超长块滑窗切分
        chunks: list[ChunkDraft] = []
        seq = 0
        for block in grouped:
            text = block.text.strip()
            if not text:
                continue
            if len(text) <= MAX_CHUNK_CHARS:
                chunks.append(
                    ChunkDraft(
                        text=text,
                        heading_path=block.heading_path,
                        article_no=block.article_no,
                        page_no=block.page_no,
                        seq=seq,
                        quality=parsed.quality,
                    )
                )
                seq += 1
                continue
            for piece in self._splitter.split_text(text):
                piece = piece.strip()
                if len(piece) < MIN_CHUNK_CHARS and chunks:
                    # 过短的尾块并入上一块，避免碎片
                    chunks[-1].text += "\n" + piece
                    continue
                chunks.append(
                    ChunkDraft(
                        text=piece,
                        heading_path=block.heading_path,
                        article_no=block.article_no,
                        page_no=block.page_no,
                        seq=seq,
                        quality=parsed.quality,
                    )
                )
                seq += 1

        return chunks

    @staticmethod
    def _flush(block: ParsedBlock, buffer: list[str]) -> ParsedBlock:
        return ParsedBlock(
            text="\n".join(buffer),
            heading_path=block.heading_path,
            page_no=block.page_no,
            article_no=block.article_no,
        )


chunker = LegalChunker()
