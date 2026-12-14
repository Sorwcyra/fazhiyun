"""问答缓存（qa_cache）单元测试：不连真实 Redis，用内存假客户端。"""

from __future__ import annotations

import pytest

from app.services import qa_cache


class FakeRedis:
    """最小 redis 假实现：只覆盖 get / setex / incr。"""

    def __init__(self, boom: bool = False):
        self.store: dict[str, str] = {}
        self.boom = boom

    def _check(self):
        if self.boom:
            raise ConnectionError("redis 不可达（模拟）")

    def get(self, key):
        self._check()
        return self.store.get(key)

    def setex(self, key, ttl, value):
        self._check()
        self.store[key] = value

    def incr(self, key):
        self._check()
        self.store[key] = str(int(self.store.get(key, 0)) + 1)
        return int(self.store[key])


@pytest.fixture
def fake(monkeypatch):
    r = FakeRedis()
    monkeypatch.setattr(qa_cache, "get_redis", lambda: r)
    return r


def test_normalize_question_ignores_whitespace_and_case():
    assert qa_cache.normalize_question("  长江保护法\n 要求 ? ") == "长江保护法要求?"


def test_cache_key_is_stable_and_param_sensitive(fake):
    k1 = qa_cache._cache_key("kb1", 3, "问题A", "cloud:agnes", 5, 0.15)
    k2 = qa_cache._cache_key("kb1", 3, " 问题A ", "cloud:agnes", 5, 0.15)
    assert k1 == k2  # 空白不影响

    # 下列任一维度不同，键必须不同（否则会答非所问）
    assert k1 != qa_cache._cache_key("kb2", 3, "问题A", "cloud:agnes", 5, 0.15)   # 换知识库
    assert k1 != qa_cache._cache_key("kb1", 4, "问题A", "cloud:agnes", 5, 0.15)   # 换版本
    assert k1 != qa_cache._cache_key("kb1", 3, "问题B", "cloud:agnes", 5, 0.15)   # 换问题
    assert k1 != qa_cache._cache_key("kb1", 3, "问题A", "cloud:ling", 5, 0.15)    # 换模型
    assert k1 != qa_cache._cache_key("kb1", 3, "问题A", "cloud:agnes", 8, 0.15)   # 换 top_n
    assert k1 != qa_cache._cache_key("kb1", 3, "问题A", "cloud:agnes", 5, 0.30)   # 换阈值


def test_store_then_lookup_roundtrip(fake):
    cites = [{"index": 1, "article_no": "第七十五条", "snippet": "……"}]
    assert qa_cache.lookup("kb1", "问题A", "m1") is None          # 初始未命中
    qa_cache.store("kb1", "问题A", "m1", "答案正文", cites)
    hit = qa_cache.lookup("kb1", "问题A", "m1")
    assert hit is not None
    assert hit["answer"] == "答案正文"
    assert hit["citations"] == cites
    assert hit["model"] == "m1"
    assert hit["created_at"] > 0


def test_epoch_bump_invalidates_old_entries(fake):
    cites = [{"index": 1}]
    qa_cache.store("kb1", "问题A", "m1", "旧答案", cites)
    assert qa_cache.lookup("kb1", "问题A", "m1") is not None
    qa_cache.bump_kb_epoch("kb1")                     # 模拟知识库变动
    assert qa_cache.lookup("kb1", "问题A", "m1") is None   # 旧键自然失效
    qa_cache.store("kb1", "问题A", "m1", "新答案", cites)
    assert qa_cache.lookup("kb1", "问题A", "m1")["answer"] == "新答案"


def test_cache_fails_open_when_redis_down(monkeypatch):
    """Redis 故障必须降级为「无缓存」，不能抛异常打断问答。"""
    broken = FakeRedis(boom=True)
    monkeypatch.setattr(qa_cache, "get_redis", lambda: broken)
    assert qa_cache.kb_epoch("kb1") == 0
    assert qa_cache.lookup("kb1", "问题A", "m1") is None
    qa_cache.store("kb1", "问题A", "m1", "答案", [])   # 不应抛异常
    qa_cache.bump_kb_epoch("kb1")                     # 不应抛异常


def test_cache_disabled_by_settings(monkeypatch, fake):
    monkeypatch.setattr(qa_cache.settings, "qa_cache_enabled", False)
    assert qa_cache.lookup("kb1", "问题A", "m1") is None
    qa_cache.store("kb1", "问题A", "m1", "答案", [])
    assert fake.store == {}                            # 什么也没写


def test_cache_separates_retrieval_models(monkeypatch):
    args = ("kb", 1, "问题", "model", 5, 0.15)
    monkeypatch.setattr(qa_cache.settings, "reranker_enabled", True)
    for field in ("qdrant_collection", "embedding_model", "reranker_model"):
        previous = qa_cache._cache_key(*args)
        monkeypatch.setattr(qa_cache.settings, field, "changed")
        assert previous != qa_cache._cache_key(*args)
