"""意图分流、同法条合并、查询改写判定的单元测试（不依赖外部服务）。"""

from __future__ import annotations

from app.services.citation import merge_same_article
from app.services.intent import CASE, GOVERNMENT, STATUTE, TERM, classify, hint_for, params_for
from app.services.query_rewrite import needs_rewrite
from app.services.retriever import Candidate


def test_intent_classification():
    assert classify("劳动合同法第十九条怎么规定的") == STATUTE
    assert classify("试用期是什么意思") == TERM
    assert classify("这个案子的判决依据是什么") == CASE
    assert classify("申请营业执照需要什么材料") == GOVERNMENT
    assert classify("你好") == "other"


def test_intent_params_differ_by_type():
    """案例类要多取几条（需要多个条文支撑），术语类要少取（候选多反而稀释）。"""
    case_n, case_th = params_for(CASE)
    term_n, term_th = params_for(TERM)
    assert case_n > term_n
    assert case_th < term_th
    assert hint_for(CASE) != hint_for(TERM)


def test_merge_same_article_joins_fragments():
    """同一法条被切成的多块要合并回完整条文，否则模型只看到半截法条。"""
    cands = [
        Candidate(
            chunk_id="c1", vector_id="v1", content="第七十五条 前半段",
            article_no="第七十五条", doc_id="d1", relevance=0.9,
        ),
        Candidate(
            chunk_id="c2", vector_id="v2", content="后半段的但书规定",
            article_no="第七十五条", doc_id="d1", relevance=0.8,
        ),
        Candidate(
            chunk_id="c3", vector_id="v3", content="第九十二条 法律责任",
            article_no="第九十二条", doc_id="d1", relevance=0.7,
        ),
    ]
    merged = merge_same_article(cands)

    assert len(merged) == 2
    assert "前半段" in merged[0].content and "但书规定" in merged[0].content
    assert merged[0].relevance == 0.9
    # 合并不能改动原对象（引用列表还引用着它们）
    assert cands[0].content == "第七十五条 前半段"
    assert len(cands) == 3


def test_merge_keeps_chunks_without_article_no():
    """没有条号的段落块不参与合并，各自保留。"""
    cands = [
        Candidate(chunk_id="c1", vector_id="v1", content="段落A", doc_id="d1"),
        Candidate(chunk_id="c2", vector_id="v2", content="段落B", doc_id="d1"),
    ]
    assert len(merge_same_article(cands)) == 2


def test_merge_dedupes_identical_content():
    """同一块被向量与关键词两路都命中时，不能重复拼接。"""
    cands = [
        Candidate(chunk_id="c1", vector_id="v1", content="同一条文", article_no="第一条", doc_id="d1"),
        Candidate(chunk_id="c1", vector_id="v1", content="同一条文", article_no="第一条", doc_id="d1"),
    ]
    merged = merge_same_article(cands)
    assert len(merged) == 1
    assert merged[0].content == "同一条文"


def test_needs_rewrite_only_for_contextual_followups():
    history = [{"role": "user", "content": "劳动合同法对试用期怎么规定"}]
    assert needs_rewrite("那它呢", history) is True
    assert needs_rewrite("那试用期呢", history) is True
    # 完整问题即使有历史也不改写（省一次 LLM 调用）
    assert needs_rewrite("申请商标注册可以自行办理吗", history) is False
    # 没有历史时从不改写
    assert needs_rewrite("那它呢", []) is False
    assert needs_rewrite("那它呢", None) is False


def test_retrieval_event_distinguishes_cache_from_live_results():
    from app.services.rag import _retrieval_event

    cached = _retrieval_event([], cached=True)
    assert cached["data"] == {
        "cached": True, "candidates": 0, "reranked": 0, "passed": 0, "items": []
    }
    hit = Candidate("id", "vid", "正文")
    assert _retrieval_event([hit], 10, 3)["data"] == {
        "cached": False, "candidates": 10, "reranked": 3, "passed": 1, "items": [hit.to_dict()]
    }
