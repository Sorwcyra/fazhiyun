"""混合检索融合逻辑与降级路径的单元测试（不依赖 MySQL / Qdrant）。"""

from __future__ import annotations

from app.services import retriever as retriever_mod
from app.services.retriever import HybridRetriever


def test_rrf_ranks_dual_source_first(monkeypatch):
    """同时被两路召回的块，融合分应高于任一单路召回（RRF 的核心性质）。"""
    vector_hits = [
        {"chunk_id": "a", "vector_id": "va", "content": "A", "score": 0.90},
        {"chunk_id": "b", "vector_id": "vb", "content": "B", "score": 0.80},
    ]
    keyword_hits = [
        {"chunk_id": "b", "vector_id": "vb", "content": "B", "score": 12.0},
        {"chunk_id": "c", "vector_id": "vc", "content": "C", "score": 8.0},
    ]
    monkeypatch.setattr(HybridRetriever, "_vector_search", lambda self, q, kb, limit: vector_hits)
    monkeypatch.setattr(retriever_mod.keyword_index, "search", lambda q, kb, limit: keyword_hits)

    out = HybridRetriever().retrieve("劳动合同", "kb1", top_k=3)

    assert [c.chunk_id for c in out][0] == "b"
    assert {c.chunk_id for c in out} == {"a", "b", "c"}
    b = next(c for c in out if c.chunk_id == "b")
    assert set(b.sources) == {"vector", "keyword"}
    # 融合分高于任一单路：1/(60+2) + 1/(60+1)
    assert b.fused_score > 1 / (retriever_mod.RRF_K + 1)


def test_deduplicates_same_chunk_across_sources(monkeypatch):
    """同一块被两路命中时只能出现一次，且分数合并而非覆盖。"""
    hits = [{"chunk_id": "x", "vector_id": "vx", "content": "X", "score": 0.7}]
    monkeypatch.setattr(HybridRetriever, "_vector_search", lambda self, q, kb, limit: hits)
    monkeypatch.setattr(retriever_mod.keyword_index, "search", lambda q, kb, limit: hits)

    out = HybridRetriever().retrieve("问题", "kb1", top_k=5)

    assert len(out) == 1
    assert out[0].vector_score == 0.7
    assert out[0].keyword_score == 0.7


def test_falls_back_to_scroll_when_index_unavailable(monkeypatch):
    """全文索引不可用（返回 None）时必须走降级路径，而不是静默丢掉关键词一路。"""
    called = {"scroll": 0}

    def fake_scroll(self, query, kb_id, limit, scan_limit):
        called["scroll"] += 1
        return []

    monkeypatch.setattr(retriever_mod.keyword_index, "search", lambda q, kb, limit: None)
    monkeypatch.setattr(HybridRetriever, "_keyword_search_scroll", fake_scroll)
    monkeypatch.setattr(HybridRetriever, "_vector_search", lambda self, q, kb, limit: [])

    HybridRetriever().retrieve("问题", "kb1", top_k=3)

    assert called["scroll"] == 1


def test_empty_query_short_circuits_without_touching_db():
    """空查询直接返回空列表，不能触发数据库连接。"""
    from app.services.keyword_index import KeywordIndex

    idx = KeywordIndex()
    assert idx.search("", "kb1", 10) == []
    assert idx.search("   ", "kb1", 10) == []


def test_is_local_url_detection():
    """本机地址必须能识别出来（否则系统代理会 MITM 本地向量服务）。"""
    from app.services.http_client import is_local_url

    assert is_local_url("http://127.0.0.1:8080/v1")
    assert is_local_url("http://localhost:11434/v1")
    assert is_local_url("http://0.0.0.0:8000/v1")
    assert not is_local_url("https://api.siliconflow.cn/v1")
    assert not is_local_url("")
