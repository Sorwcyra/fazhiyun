"""Prometheus 指标：把 RAG 链路的耗时与质量暴露成可查询的数字。

设计取舍：
- **阶段耗时用 Histogram 而不是 Summary**：需要跨实例聚合（多 worker 后 Summary 的分位数
  无法正确合并），且要看 P50/P95/P99 而不只是均值。
- **标签保持低基数**：`stage` 只有固定几个值，绝不把 doc_id / 问题文本塞进标签，
  否则 Prometheus 时序会爆炸。
- 指标名统一 `fzy_` 前缀，避免与依赖库的默认指标混在一起。
"""

from __future__ import annotations

from prometheus_client import Counter, Gauge, Histogram

# ---------------- HTTP 层 ----------------
HTTP_REQUESTS = Counter(
    "fzy_http_requests_total",
    "HTTP 请求数",
    ["method", "route", "status"],
)

HTTP_DURATION = Histogram(
    "fzy_http_request_seconds",
    "HTTP 请求耗时",
    ["method", "route"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60),
)

# ---------------- RAG 链路 ----------------
RAG_STAGE = Histogram(
    "fzy_rag_stage_seconds",
    "RAG 各阶段耗时",
    ["stage"],  # rewrite | retrieve | rerank | generate | total
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60, 120),
)

RAG_REQUESTS = Counter(
    "fzy_rag_requests_total",
    "问答结果计数",
    ["result"],  # answered | refused | error | cached
)

RETRIEVAL_CANDIDATES = Histogram(
    "fzy_retrieval_candidates",
    "检索候选数量",
    ["stage"],  # recalled | passed
    buckets=(0, 1, 2, 3, 5, 8, 13, 20, 30, 50, 100),
)

RETRIEVAL_INTENT = Counter(
    "fzy_retrieval_intent_total",
    "问题意图分布",
    ["intent"],  # statute | term | case | government | other
)

QA_CACHE = Counter(
    "fzy_qa_cache_total",
    "问答缓存命中情况",
    ["result"],  # hit | miss | bypass
)

MODEL_CALLS = Counter(
    "fzy_model_calls_total",
    "模型调用结果",
    ["provider", "result"],  # result: ok | error
)

KEYWORD_INDEX_READY = Gauge(
    "fzy_keyword_index_ready",
    "MySQL 全文索引是否可用（1=可用，0=降级中）",
)
