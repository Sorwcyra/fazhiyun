"""混合检索：向量召回 + 关键词召回，RRF 融合去重。

对应 FZY-SRS-001 §5.4 / §6.2「混合检索」能力。

关键词一路有两条实现：
- **主路径**：MySQL 全文索引（ngram 分词）—— 覆盖全库，索引在数据库侧，见 keyword_index。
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


class HybridRetriever:
    def retrieve(
        self,
        query: str,
        kb_id: str,
        top_k: int = 20,
        vector_limit: int | None = None,
        keyword_scan_limit: int = 2000,
    ) -> list[Candidate]:
        limit = vector_limit or top_k
        vector_hits = self._vector_search(query, kb_id, limit)
        keyword_hits = self._keyword_search(query, kb_id, limit, keyword_scan_limit)

        merged: dict[str, Candidate] = {}
        vector_rank: dict[str, int] = {}
        keyword_rank: dict[str, int] = {}

        for rank, hit in enumerate(vector_hits, start=1):
            cid = hit.get("chunk_id") or hit.get("vector_id", "")
            cand = merged.setdefault(
                cid,
                Candidate(
                    chunk_id=cid,
                    vector_id=hit.get("vector_id", ""),
                    content=hit.get("content", ""),
                    heading_path=hit.get("heading_path", ""),
                    article_no=hit.get("article_no"),
                    page_no=hit.get("page_no"),
                    doc_id=hit.get("doc_id", ""),
                    kb_id=kb_id,
                ),
            )
            cand.vector_score = float(hit.get("score", 0.0))
            cand.sources.append("vector")
            vector_rank[cid] = rank

        for rank, hit in enumerate(keyword_hits, start=1):
            cid = hit["chunk_id"]
            cand = merged.setdefault(
                cid,
                Candidate(
                    chunk_id=cid,
                    vector_id=hit.get("vector_id", ""),
                    content=hit.get("content", ""),
                    heading_path=hit.get("heading_path", ""),
                    article_no=hit.get("article_no"),
                    page_no=hit.get("page_no"),
                    doc_id=hit.get("doc_id", ""),
                    kb_id=kb_id,
                ),
            )
            cand.keyword_score = hit["score"]
            if "keyword" not in cand.sources:
                cand.sources.append("keyword")
            keyword_rank[cid] = rank

        # RRF 融合
        for cid, cand in merged.items():
            score = 0.0
            if cid in vector_rank:
                score += 1.0 / (RRF_K + vector_rank[cid])
            if cid in keyword_rank:
                score += 1.0 / (RRF_K + keyword_rank[cid])
            cand.fused_score = score

        ranked = sorted(merged.values(), key=lambda c: c.fused_score, reverse=True)
        return ranked[:top_k]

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
        hits = keyword_index.search(query, kb_id, limit)
        if hits is not None:
            return hits
        return self._keyword_search_scroll(query, kb_id, limit, scan_limit)

    def _keyword_search_scroll(
        self, query: str, kb_id: str, limit: int, scan_limit: int
    ) -> list[dict]:
        """降级实现：拉 payload 回进程内算 BM25（字符 bigram 分词）。"""
        docs = vector_store.scroll_by_kb(kb_id, limit=scan_limit)
        if not docs:
            return []
        q_tokens = _tokenize(query)
        if not q_tokens:
            return []

        doc_tokens = [_tokenize(d.get("content", "")) for d in docs]
        doc_len = [len(t) or 1 for t in doc_tokens]
        avg_len = sum(doc_len) / len(doc_len)
        df: Counter[str] = Counter()
        for tokens in doc_tokens:
            for tok in set(tokens):
                df[tok] += 1
        n_docs = len(docs)
        k1, b = 1.5, 0.75

        scored: list[tuple[float, dict]] = []
        for doc, tokens, dl in zip(docs, doc_tokens, doc_len, strict=False):
            tf = Counter(tokens)
            score = 0.0
            for tok in q_tokens:
                if tok not in tf:
                    continue
                idf = math.log(1 + (n_docs - df[tok] + 0.5) / (df[tok] + 0.5))
                denom = tf[tok] + k1 * (1 - b + b * dl / avg_len)
                score += idf * (tf[tok] * (k1 + 1)) / denom
            if score > 0:
                scored.append((score, doc))

        scored.sort(key=lambda x: x[0], reverse=True)
        out: list[dict] = []
        for score, doc in scored[:limit]:
            out.append(
                {
                    "chunk_id": doc.get("chunk_id", ""),
                    "vector_id": doc.get("vector_id", ""),
                    "content": doc.get("content", ""),
                    "heading_path": doc.get("heading_path", ""),
                    "article_no": doc.get("article_no"),
                    "page_no": doc.get("page_no"),
                    "doc_id": doc.get("doc_id", ""),
                    "score": score,
                }
            )
        return out


retriever = HybridRetriever()
