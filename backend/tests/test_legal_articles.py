from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models import Document, DocumentChunk
from app.services import legal_articles as law
from app.services.chunker import chunker
from app.services.citation import build_citations, map_answer_citations
from app.services.rag import rag_service
from app.services.retriever import Candidate, bm25


def test_article_numbers():
    assert law.article_forms("1010") == ("第一千零一十条", "第1010条")
    assert law.article_forms("五百七十七") == ("第五百七十七条", "第577条")
    assert law.article_forms("十") == ("第十条", "第10条")
    assert not law.article_forms("十百")


def test_bm25_prefers_repeated_precise_terms():
    docs = [{"content": "劳动争议"}, {"content": "劳动合同，劳动合同"}]
    assert bm25("劳动合同", docs, 1)[0]["content"] == docs[1]["content"]
    assert bm25("无关", docs, 1) == []


def test_exact_article_and_parent_isolation(monkeypatch):
    engine = create_engine("sqlite://")
    for table in (Document.__table__, DocumentChunk.__table__):
        table.create(engine)
    session = sessionmaker(bind=engine)
    monkeypatch.setattr(law, "SessionLocal", session)
    body = "第十条 " + "劳动合同。" * 170
    parts = list(chunker.article_children(body))
    assert len(parts) > 1
    with session.begin() as db:
        for i, (kb, title) in enumerate([("k", "劳动法"), ("k", "劳动合同法"), ("other", "劳动法")]):
            db.add(Document(id=str(i), kb_id=kb, title="中华人民共和国"+title,
                            source_type="file", source_ref="file", created_by="test", status="indexed"))
            for seq, content in enumerate(parts if not i else ["其他法律"]):
                db.add(DocumentChunk(id=f"{i}-{seq}", kb_id=kb, doc_id=str(i), content=content,
                                     article_no="第十条", seq=seq, status="active"))
        db.add(DocumentChunk(id="off", kb_id="k", doc_id="0", content="停用",
                             article_no="第十条", seq=10, status="disabled"))
    assert law.exact_article("第10条", "k") is None
    assert law.exact_article("劳动法第十条和第九条", "k") is None
    hits = rag_service.retrieve("请解释《劳动法》第10条", "k")[2]
    assert len(hits) == 1 and hits[0].content == body
    assert hits[0].sources == ["metadata", "parent"]
    tail = Candidate("0-1", "", parts[1], doc_id="0", article_no="第十条")
    assert law.expand_articles([tail], "k")[0].content == body


def test_ambiguous_citation_needs_title():
    candidates = [Candidate(i, "", "正文", doc_id=i, article_no="第十条") for i in ("a", "b")]
    refs = build_citations(candidates, {"a": "劳动争议调解仲裁法", "b": "中华人民共和国劳动法"})
    assert map_answer_citations("第十条", candidates, refs) == []
    assert map_answer_citations("《劳动法》第10条", candidates, refs) == [refs[1]]
