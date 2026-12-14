"""引用溯源：把答案片段映射到知识块与原文位置，并校验引用有效性。

**引用标注策略**：优先按「条文编号」匹配。

原因：模型自行分配 [n] 序号时会发生串号（实测同一问题的两次回答中，
野生动植物与法律责任两处的条文号被对调，5 条引用错 2 条）。
而「第七十五条」这类条号是参考资料**内容的一部分**，模型只需复述、
无需维护「序号↔依据」的映射关系，出错概率低得多。
后端再按条号**确定性**地映射回引用列表——从机制上消除错配。
"""

from __future__ import annotations

import dataclasses
import re

from app.services.retriever import Candidate
from app.services.legal_articles import ARTICLE, article_forms, named_law

# 无条号块的兜底：参考资料N / [n]
_FALLBACK_RE = re.compile(r"(?:参考资料|\[)\s*(\d{1,2})\s*[）\]]?")


def _norm_article(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def merge_same_article(candidates: list[Candidate]) -> list[Candidate]:
    """把同一 (doc_id, article_no) 的多个块合并成完整条文。

    切块时超过子块长度上限的法条会被拆成多块（共用同一个 article_no）。检索命中其中一块时，
    喂给模型的只有片段——法条被腰斩，后半段的例外条款、但书容易整个丢掉。
    这里按条号合并，用完整条文做上下文。

    好处是不需要重建索引：条号在切块时就已经写进 payload，同一法条的多块天然可识别。
    合并后条数减少，引用列表也随之收敛，`map_answer_citations` 的条号映射依然成立。
    """
    merged: list[Candidate] = []
    index_of: dict[tuple[str, str], int] = {}
    for cand in candidates:
        if not cand.article_no:
            merged.append(dataclasses.replace(cand, sources=list(cand.sources)))
            continue
        key = (cand.doc_id, cand.article_no)
        pos = index_of.get(key)
        if pos is None:
            index_of[key] = len(merged)
            merged.append(dataclasses.replace(cand, sources=list(cand.sources)))
            continue
        existing = merged[pos]
        # 同一块可能被向量与关键词两路都命中，追加前先判重
        if cand.content and cand.content not in existing.content:
            existing.content = existing.content.rstrip() + "\n" + cand.content
        # 保留更高的相关性分，避免合并后分数被拉低
        existing.relevance = max(existing.relevance, cand.relevance)
    return merged


def build_citations(candidates: list[Candidate], doc_titles: dict[str, str] | None = None) -> list[dict]:
    """构造引用列表（编号从 1 开始，与提示词中的 [n] 对应）。"""
    doc_titles = doc_titles or {}
    citations: list[dict] = []
    for idx, cand in enumerate(candidates, start=1):
        score = cand.relevance or (
            cand.rerank_score if cand.rerank_score is not None else cand.fused_score
        )
        citations.append(
            {
                "index": idx,
                "chunk_id": cand.chunk_id,
                "vector_id": cand.vector_id,
                "doc_id": cand.doc_id,
                "doc_title": doc_titles.get(cand.doc_id, ""),
                "heading_path": cand.heading_path,
                "article_no": cand.article_no,
                "page_no": cand.page_no,
                "score": round(score, 4),
                "snippet": cand.content[:200],
            }
        )
    return citations


def build_context(candidates: list[Candidate], doc_titles: dict[str, str] | None = None) -> str:
    """把候选块拼为带编号的参考资料文本。

    条文编号放在最显眼位置（来源行的第一个标识），提示词要求模型复述它，
    而不是依赖 [n] 序号。
    """
    doc_titles = doc_titles or {}
    parts: list[str] = []
    for idx, cand in enumerate(candidates, start=1):
        source_bits = []
        if cand.article_no:
            source_bits.append(cand.article_no)      # 条号优先，作为主标识
        title = doc_titles.get(cand.doc_id)
        if title:
            source_bits.append(title)
        if cand.heading_path:
            source_bits.append(cand.heading_path)
        if cand.page_no:
            source_bits.append(f"第{cand.page_no}页")
        source = " · ".join(source_bits) if source_bits else "知识库片段"
        parts.append(f"【参考资料{idx}】来源：{source}\n{cand.content}")
    return "\n\n".join(parts)


def map_answer_citations(
    answer: str, candidates: list[Candidate], citations: list[dict]
) -> list[dict]:
    """把答案里的引用标记**确定性**地映射回引用列表。

    1) 先按条文编号匹配（模型复述参考资料里的条号）；
    2) 无条号的块回退到（参考资料N）/ [n]；
    3) 都匹配不上则返回空列表，**绝不猜测**对应关系。
    返回按答案中出现顺序排列的引用。
    """
    if not candidates or not citations:
        return []

    by_article: dict[str, list[dict]] = {}
    for cand, cit in zip(candidates, citations, strict=False):
        if cand.article_no:
            by_article.setdefault(_norm_article(cand.article_no), []).append(cit)

    used: list[dict] = []
    seen: set[int] = set()
    matches = list(ARTICLE.finditer(answer or ""))
    for m in matches:
        hits = [cit for form in article_forms(m[1]) for cit in by_article.get(form, [])]
        prefix = answer[:m.start()].rstrip()
        if len(hits) > 1 or prefix.endswith("》"):
            hits = [cit for cit in hits if named_law(prefix, cit["doc_title"]
                    or cit["heading_path"].split("｜")[0].strip())]
        if len(hits) == 1 and hits[0]["index"] not in seen:
            seen.add(hits[0]["index"])
            used.append(hits[0])
    if matches:
        return used

    # 兜底：序号引用
    for m in _FALLBACK_RE.finditer(answer or ""):
        n = int(m.group(1))
        if 1 <= n <= len(citations):
            cit = citations[n - 1]
            if cit["index"] not in seen:
                seen.add(cit["index"])
                used.append(cit)
    return used
