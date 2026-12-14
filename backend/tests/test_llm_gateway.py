"""llm_gateway 空答案防护：推理型模型把 token 全烧在思考上时必须报错，不能静默返回空答案。"""

from __future__ import annotations

import pytest

from app.services.llm_gateway import LLMClient


class _Chunk:
    """伪装成 langchain 的 AIMessageChunk。"""

    def __init__(self, content: str = "", reasoning: str = ""):
        self.content = content
        self.additional_kwargs = {"reasoning_content": reasoning} if reasoning else {}


class _FakeClient:
    def __init__(self, chunks: list[_Chunk]):
        self._chunks = chunks

    def stream(self, messages):  # noqa: ARG002
        return iter(self._chunks)


def _client_with(chunks: list[_Chunk]) -> LLMClient:
    c = LLMClient(base_url="http://x/v1", api_key="k", model="m")
    c._client = _FakeClient(chunks)
    return c


def test_empty_content_raises_with_reasoning_hint():
    """只有 reasoning_content、没有 content → 必须抛错并提示。"""
    c = _client_with([_Chunk(content="", reasoning="思考思考思考") for _ in range(3)])
    with pytest.raises(RuntimeError, match="空答案"):
        list(c.stream([]))


def test_empty_content_without_reasoning_raises():
    c = _client_with([_Chunk(content="")])
    with pytest.raises(RuntimeError, match="空答案"):
        list(c.stream([]))


def test_normal_content_passes_through():
    c = _client_with([_Chunk(content="第七十五条"), _Chunk(content="规定资金保障。")])
    assert list(c.stream([])) == ["第七十五条", "规定资金保障。"]


def test_reasoning_then_content_is_fine():
    """先思考后作答（正常推理模型行为）不应被误判。"""
    c = _client_with([_Chunk(content="", reasoning="想想"), _Chunk(content="答案")])
    assert list(c.stream([])) == ["答案"]


def test_empty_stream_retry_never_emits_leading_whitespace(monkeypatch):
    c = _client_with([])
    runs = iter([[_Chunk("  ")], [_Chunk("完整回答")]])
    monkeypatch.setattr(c._client, "stream", lambda _: iter(next(runs)))
    assert list(c.stream([])) == ["完整回答"]


def test_interrupted_stream_does_not_repeat_text(monkeypatch):
    c = _client_with([])
    calls = []

    def interrupted(_):
        calls.append(1)
        yield _Chunk("已显示的部分")
        raise TimeoutError

    monkeypatch.setattr(c._client, "stream", interrupted)
    stream = c.stream([])
    assert next(stream) == "已显示的部分"
    with pytest.raises(TimeoutError):
        next(stream)
    assert len(calls) == 1


def test_repetition_is_not_published_as_complete():
    with pytest.raises(RuntimeError, match="重复"):
        list(_client_with([_Chunk("!" * 35)]).stream([]))


def test_truncated_stream_is_not_a_completed_answer():
    last = _Chunk()
    last.response_metadata = {"finish_reason": "length"}
    with pytest.raises(RuntimeError, match="上限"):
        list(_client_with([_Chunk("前半句"), last]).stream([]))


@pytest.mark.parametrize("cited", [True, False])
def test_stream_matches_persisted_answer_and_only_caches_verified_citations(monkeypatch, cited):
    from app.services import rag
    from app.services.retriever import Candidate

    candidate = Candidate("a", "v", "第一条 测试", article_no="第一条", doc_id="d")
    answer = "测试（《测试法》第一条）。" if cited else "未找到依据。"
    client = _client_with([_Chunk(answer)])
    stored = []
    monkeypatch.setattr(rag, "resolve_client", lambda *_: (client, "test"))
    monkeypatch.setattr(rag.rag_service, "retrieve", lambda *_: (1, 1, [candidate]))
    monkeypatch.setattr(rag.rag_service, "_doc_titles", lambda *_: {"d": "测试法"})
    monkeypatch.setattr(rag.qa_cache, "store", lambda *args: stored.append(args[3]))
    events = list(rag.rag_service.answer_stream(None, "测试问题", "kb", bypass_cache=True))
    body = "".join(e["data"]["delta"] for e in events if e["event"] == "message")
    assert events[-1]["event"] == "done"
    assert body == events[-1]["data"]["answer"]
    assert body.count("不构成法律意见") == 1
    assert stored == ([body] if cited else [])
