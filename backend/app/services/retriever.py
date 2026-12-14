"""混合检索：向量召回 + 关键词召回，RRF 融合去重。

对应 FZY-SRS-001 §5.4 / §6.2「混合检索」能力。

关键词一路有两条实现：
- **主路径**：MySQL 全文索引（ngram 分词）+ 候选池 BM25—— 覆盖全库，索引在数据库侧，见 keyword_index。
- **降级路径**：Qdrant scroll 回进程内算 BM25 —— 只覆盖前 2000 条，仅在全索引不可用时兜底。

RRF 融合只吃名次、不吃分数，所以两路的打分量纲不同不影响融合结果。
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass, field

from app.services.embedding import embedding_client
from app.services.keyword_index import keyword_index
from app.services.legal_articles import exact_article
from app.services.vector_store import vector_store

RRF_K = 60


@dataclass
class Candidate:
    chunk_id: str
    vector_id: str
    content: str
    heading_path: str = ""
    article_no: str | None = None
    page_no: int | None = None
    doc_id: str = ""
    kb_id: str = ""
    vector_score: float = 0.0
    keyword_score: float = 0.0
    fused_score: float = 0.0
    rerank_score: float | None = None
    relevance: float = 0.0
    sources: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "chunk_id": self.chunk_id,
            "vector_id": self.vector_id,
            "doc_id": self.doc_id,
            "kb_id": self.kb_id,
            "content": self.content,
            "heading_path": self.heading_path,
            "article_no": self.article_no,
            "page_no": self.page_no,
            "vector_score": round(self.vector_score, 4),
            "keyword_score": round(self.keyword_score, 4),
            "fused_score": round(self.fused_score, 4),
            "rerank_score": None if self.rerank_score is None else round(self.rerank_score, 4),
            "relevance": round(self.relevance, 4),
            "sources": self.sources,
        }


# 关键词分饱和映射常数：kw / (kw + K) ∈ (0,1)，用于无重排时与相似度量纲对齐
KEYWORD_SATURATION_K = 10.0


def relevance_of(cand: Candidate) -> float:
    """统一量纲的相关性分，用于阈值判定。

    优先级：重排分 → 向量余弦相似度 → 关键词分饱和映射。
    避免把 RRF 融合分（量纲约 1/(60+rank)，0~0.033）直接与相似度阈值比较。
    """
    if "metadata" in cand.sources:
        return 1.0
    if cand.rerank_score is not None:
        return float(cand.rerank_score)
    if cand.vector_score > 0:
        return float(cand.vector_score)
    if cand.keyword_score > 0:
        return float(cand.keyword_score) / (float(cand.keyword_score) + KEYWORD_SATURATION_K)
    return 0.0


_TOKEN_RE = re.compile(r"[\u4e00-\u9fff]|[a-zA-Z0-9]+")


def _tokenize(text: str) -> list[str]:
    """中文按字符 + 双字组合，英文数字按词切分。"""
    raw = _TOKEN_RE.findall(text.lower())
    tokens: list[str] = []
    cjk_run: list[str] = []
    for tok in raw:
        if len(tok) == 1 and "\u4e00" <= tok <= "\u9fff":
            cjk_run.append(tok)
            tokens.append(tok)
        else:
            if len(cjk_run) >= 2:
                tokens.extend(cjk_run[i] + cjk_run[i + 1] for i in range(len(cjk_run) - 1))
            cjk_run = []
            tokens.append(tok)
    if len(cjk_run) >= 2:
        tokens.extend(cjk_run[i] + cjk_run[i + 1] for i in range(len(cjk_run) - 1))
    return tokens


def bm25(query: str, docs: list[dict], limit: int) -> list[dict]:
    """在全文候选池内计算 BM25，统计量仅来自本次候选。"""
    if not docs:
        return []
    q_tokens = sorted(set(_tokenize(query)))
    if not q_tokens:
        return []

    frequencies = [Counter(_tokenize(doc.get("content", ""))) for doc in docs]
    lengths = [sum(tf.values()) or 1 for tf in frequencies]
    n = len(docs)
    avg_len = sum(lengths) / n
    df = Counter(token for tf in frequencies for token in tf)
    # 同一候选池内每个查询词的 IDF 固定，只计算一次。
    idf = {t: math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5)) for t in q_tokens}
    k1, b = 1.5, 0.75
    scored: list[tuple[float, dict]] = []
    for doc, tf, length in zip(docs, frequencies, lengths, strict=True):
        norm = k1 * (1 - b + b * length / avg_len)
        score = sum(
            weight * (tf[t] * (k1 + 1)) / (tf[t] + norm)
            for t, weight in idf.items() if t in tf
        )
        if score > 0:
            scored.append((score, doc))

    scored.sort(key=lambda x: x[0], reverse=True)
    return [{**doc, "score": score} for score, doc in scored[:limit]]


class HybridRetriever:
    def retrieve(
        self,
        query: str,
        kb_id: str,
        top_k: int = 20,
        vector_limit: int | None = None,
        keyword_scan_limit: int = 2000,
    ) -> list[Candidate]:
        exact = exact_article(query, kb_id)
        if exact is not None:
            return [Candidate(
                chunk_id=exact.id, vector_id=exact.vector_id or "", content=exact.content,
                doc_id=exact.doc_id, kb_id=kb_id, article_no=exact.article_no,
                heading_path=exact.heading_path, page_no=exact.page_no,
                sources=["metadata"], fused_score=1.0, relevance=1.0,
            )]
        limit = vector_limit or top_k
        # Snapshot imports index full text without creating external embeddings.
        vector_hits = [] if kb_id.startswith("kb_snapshot_") else self._vector_search(query, kb_id, limit)
        keyword_hits = self._keyword_search(query, kb_id, limit, keyword_scan_limit)

        return self._fuse(kb_id, vector_hits, keyword_hits, top_k)

    @staticmethod
    def _fuse(
        kb_id: str, vector_hits: list[dict], keyword_hits: list[dict], top_k: int
    ) -> list[Candidate]:
        """同一知识块每路只计一次，保留各路原始分用于阈值判定。"""
        merged: dict[str, Candidate] = {}
        for source, hits in (("vector", vector_hits), ("keyword", keyword_hits)):
            for rank, hit in enumerate(hits, start=1):
                cid = hit.get("chunk_id") or hit.get("vector_id")
                if not cid:
                    continue
                if cid not in merged:
                    merged[cid] = Candidate(
                        chunk_id=cid, kb_id=kb_id, doc_id=hit.get("doc_id", ""),
                        vector_id=hit.get("vector_id", ""), content=hit.get("content", ""),
                        heading_path=hit.get("heading_path", ""),
                        article_no=hit.get("article_no"), page_no=hit.get("page_no"),
                    )
                cand = merged[cid]
                if source in cand.sources:
                    continue
                cand.sources.append(source)
                cand.fused_score += 1.0 / (RRF_K + rank)
                score = float(hit.get("score", 0.0))
                if source == "vector":
                    cand.vector_score = score
                else:
                    cand.keyword_score = score

        return sorted(merged.values(), key=lambda c: c.fused_score, reverse=True)[:top_k]

    # ---------------- 向量一路 ----------------
    def _vector_search(self, query: str, kb_id: str, limit: int) -> list[dict]:
        vector = embedding_client.embed_query(query)
        return vector_store.search(vector, kb_id=kb_id, limit=limit)

    # ---------------- 关键词一路 ----------------
    def _keyword_search(self, query: str, kb_id: str, limit: int, scan_limit: int) -> list[dict]:
        """优先走全库全文索引；不可用时降级为 Qdrant 扫描。

        降级路径只覆盖前 scan_limit 条（默认 2000），在 58k 块的库上仅占 3.4%，
        是保可用性的兜底而非等价替代 —— 索引建好后这条路径不该再被走到。
        """
        hits = keyword_index.search(query, kb_id, max(limit, min(200, limit * 5)))
        if hits is not None:
            return bm25(query, hits, limit) or hits[:limit]
        if kb_id.startswith("kb_snapshot_"):
            raise RuntimeError("法规快照需要 MySQL 全文索引，请检查 /healthz 的 keyword_index")
        return self._keyword_search_scroll(query, kb_id, limit, scan_limit)

    def _keyword_search_scroll(
        self, query: str, kb_id: str, limit: int, scan_limit: int
    ) -> list[dict]:
        """降级实现：拉 payload 回进程内算 BM25（字符 bigram 分词）。"""
        docs = vector_store.scroll_by_kb(kb_id, limit=scan_limit)
        if not docs:
            return []
        return bm25(query, docs, limit)


retriever = HybridRetriever()
