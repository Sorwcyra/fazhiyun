"""云端检索的响应校验和降级行为，不依赖外网。"""
import httpx
import pytest

from app.services import embedding, reranker
from app.services.http_client import use_direct_connection
from app.services.retriever import Candidate


def mock_response(monkeypatch, module, body):
    def respond(request):
        return httpx.Response(200, json=body)

    client = httpx.Client(transport=httpx.MockTransport(respond))
    monkeypatch.setattr(module, "get_client", lambda *args, **kwargs: client)
    return client


def test_direct_endpoint_matches_hostname_only():
    assert use_direct_connection("https://api.siliconflow.cn/v1")
    assert not use_direct_connection("https://api.siliconflow.cn.example.com/v1")


def test_wrong_embedding_size_is_rejected(monkeypatch):
    with mock_response(monkeypatch, embedding, {"data": [{"index": 0, "embedding": [0.1]}]}):
        with pytest.raises(ValueError, match="维度"):
            embedding.embedding_client._remote_embed(["测试"])


def test_partial_rerank_preserves_original_order(monkeypatch, caplog):
    candidates = [Candidate(str(i), "", "测试") for i in range(2)]
    client = reranker.RerankerClient()
    client.enabled = True
    with mock_response(monkeypatch, reranker, {"results": [{"index": 1, "relevance_score": 1}]}):
        assert client.rerank("测试", candidates, 1) == candidates[:1]
        assert "重排失败" in caplog.text
