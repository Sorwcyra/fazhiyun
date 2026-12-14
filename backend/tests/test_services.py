"""解析 / 切块 / 检索融合的单元测试（不依赖外部服务）。"""

from __future__ import annotations

from app.services.chunker import chunker
from app.services.citation import build_citations, build_context, map_answer_citations
from app.services.parser import parser
from app.services.retriever import Candidate, _tokenize, relevance_of


def test_parse_markdown_keeps_heading_path():
    md = "# 民法典\n\n## 总则\n\n第一条 为了保护民事主体的合法权益。\n\n第二条 民法调整平等主体之间的人身关系。"
    parsed = parser.parse(md.encode("utf-8"), "民法典.md")
    assert parsed.title == "民法典"
    assert parsed.quality == "ok"
    assert any("总则" in b.heading_path for b in parsed.blocks)
    assert any(b.article_no == "第一条" for b in parsed.blocks)


def test_parse_pdf_like_text_marks_degraded():
    text = "这是一段没有条款结构的扫描件文本。" * 20
    parsed = parser.parse(text.encode("utf-8"), "扫描件.txt")
    assert parsed.quality == "degraded"


def test_chunker_splits_by_article():
    md = "# 法\n\n第一条 内容一。\n\n第二条 内容二。"
    parsed = parser.parse(md.encode("utf-8"), "f.md")
    chunks = chunker.chunk(parsed)
    articles = {c.article_no for c in chunks}
    assert "第一条" in articles
    assert "第二条" in articles


def test_long_article_is_windowed():
    long_article = "第一条 " + ("内容" * 800)
    parsed = parser.parse(long_article.encode("utf-8"), "f.md")
    chunks = chunker.chunk(parsed)
    assert len(chunks) >= 2


def test_tokenize_chinese_bigrams():
    tokens = _tokenize("法律条文")
    assert "法律" in tokens
    assert "条文" in tokens


def test_citation_build_and_extract():
    cands = [
        Candidate(chunk_id="c1", vector_id="v1", content="第一条 内容", article_no="第一条", doc_id="d1"),
        Candidate(chunk_id="c2", vector_id="v2", content="第二条 内容", article_no="第二条", doc_id="d1"),
    ]
    citations = build_citations(cands, {"d1": "民法典"})
    assert len(citations) == 2
    assert citations[0]["index"] == 1
    context = build_context(cands, {"d1": "民法典"})
    assert "参考资料1" in context and "参考资料2" in context


def test_map_answer_citations_by_article_no():
    """核心修复：引用必须按条文编号确定性映射，杜绝模型串号。"""
    cands = [
        Candidate(chunk_id="c1", vector_id="v1", content="第七十五条 资金保障", article_no="第七十五条", doc_id="d1"),
        Candidate(chunk_id="c2", vector_id="v2", content="第九十二条 法律责任", article_no="第九十二条", doc_id="d1"),
    ]
    citations = build_citations(cands, {"d1": "长江保护法"})
    # 模型复述条号（不再依赖 [n] 序号）→ 正确映射回对应条文
    ans = "违反本法规定的，依照第九十二条承担法律责任；（第七十五条）明确资金保障。"
    mapped = map_answer_citations(ans, cands, citations)
    assert [c["article_no"] for c in mapped] == ["第九十二条", "第七十五条"]

    # 完全无条号、也无 [n] → 不猜测，返回空
    assert map_answer_citations("泛泛而谈，没有引用任何条文。", cands, citations) == []


def test_map_answer_citations_fallback_to_index():
    """无条号块回退到 [n] / 参考资料N。"""
    cands = [
        Candidate(chunk_id="c1", vector_id="v1", content="段落A", doc_id="d1"),
        Candidate(chunk_id="c2", vector_id="v2", content="段落B", doc_id="d1"),
    ]
    citations = build_citations(cands, {"d1": "文档"})
    assert [c["index"] for c in map_answer_citations("见[1]与[2]。", cands, citations)] == [1, 2]


def test_relevance_of_unifies_scale():
    """阈值判定必须与相似度同量纲，不能拿 RRF 融合分（约 0.03）直接比对。"""
    # 重排分优先
    c = Candidate(chunk_id="c", vector_id="v", content="x", rerank_score=0.8, vector_score=0.2)
    assert relevance_of(c) == 0.8
    # 无重排 → 用向量余弦
    c2 = Candidate(chunk_id="c", vector_id="v", content="x", vector_score=0.47, fused_score=0.032)
    assert relevance_of(c2) == 0.47
    assert relevance_of(c2) > 0.15  # 不应被 0.15 阈值误拒
    # 仅关键词召回 → 饱和映射到 (0,1)
    c3 = Candidate(chunk_id="c", vector_id="v", content="x", keyword_score=44.9)
    assert 0.0 < relevance_of(c3) < 1.0
    assert relevance_of(c3) > 0.15
    # 完全无信号 → 0
    c4 = Candidate(chunk_id="c", vector_id="v", content="x")
    assert relevance_of(c4) == 0.0


def test_is_degenerate_blocks_runaway_output():
    """小模型长输出会退化成重复刷屏，必须被识别并提前终止。"""
    from app.services.llm_gateway import is_degenerate

    normal = (
        "向人民法院请求保护民事权利的诉讼时效期间为三年 [1]。法律另有规定的，依照其规定 [1]。"
        "诉讼时效期间自权利人知道或者应当知道权利受到损害以及义务人之日起计算。"
    )
    assert not is_degenerate(normal)

    # 单字符无限重复（实测踩过：刷了满屏感叹号，耗时 67 秒）
    assert is_degenerate("应当加大长江" + "!" * 60)
    # 固定片段循环
    assert is_degenerate("应当加大长江流域生态环境保护和修复的财政投入" * 8)
    # 空输入
    assert not is_degenerate("")


def test_chunk_groups_preserve_order_and_metadata():
    from app.services.parser import ParsedBlock, ParsedDocument
    from app.services.legal_articles import join_parts

    blocks = [
        ParsedBlock("前言"),
        ParsedBlock("第一条 " + "正文。" * 150, "第一章", 2, "第一条"),
        ParsedBlock("补充说明", page_no=3),
        ParsedBlock("第二条 短条文", "第一章", 4, "第二条"),
    ]
    chunks = chunker.chunk(ParsedDocument(blocks=blocks, quality="degraded"))
    assert [c.seq for c in chunks] == list(range(len(chunks)))
    assert chunks[0].text == "前言" and chunks[-1].text == blocks[-1].text
    children = chunks[1:-1]
    assert all(c.page_no == 2 and c.heading_path == "第一章" for c in children)
    assert all(c.quality == "degraded" for c in chunks)
    assert join_parts([c.text for c in children]) == blocks[1].text + "\n补充说明"
