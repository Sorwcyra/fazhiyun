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
