"""问答结果缓存（Redis）：同一知识库 + 同一问题的重复提问直接复用答案。

## 为什么需要
法律问答的检索 + 重排 + 生成一次要几秒到几十秒，而用户反复问同一个问题很常见
（回归测试、演示、多人协作）。命中缓存后延迟降到毫秒级。

## 失效策略：知识库版本号（epoch）
不能简单按问题做键——知识库内容一变（导文档 / 改知识块 / 删文档 / 重建索引），
旧答案就错了。这里给每个知识库维护一个 Redis 计数器：

    键：fzy:qa:epoch:{kb_id}   值：整数，任何知识变动时 INCR +1

缓存键里带上 epoch：知识一变，epoch 变，旧键**自然失效**（等 TTL 回收），
不需要遍历删 key，也没有「删了一半新请求又写进来」的竞态。

## 失败兜底（fail-open）
Redis 挂了/超时 → 当作没有缓存，正常走完整链路。缓存是优化，不是依赖。
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import time

from app.core.config import settings
from app.core.redis_client import get_redis

log = logging.getLogger("fazhiyun")

KEY_PREFIX = "fzy:qa:v1"
_WS_RE = re.compile(r"\s+")


def normalize_question(question: str) -> str:
    """问题归一化：去掉所有空白 + 转小写。

    「长江保护法 要求?」和「长江保护法要求？」应视为同一问题。
    中文不受大小写影响，小写只为兼容英文提问。
    """
    return _WS_RE.sub("", (question or "")).strip().lower()


def _cache_key(
    kb_id: str,
    epoch: int,
    question: str,
    model_tag: str,
    top_n: int | None,
    score_threshold: float | None,
) -> str:
    """    缓存键 = 知识库 + 版本 + 问题 + 模型 + 检索参数。

    模型与检索参数也必须进键：同一个问题，换个模型或改 top_n / 阈值，答案就不同，
    混在一个键里会答非所问。
    """
    raw = "|".join(
        [
            "article-retrieval-v6-original-prompt",
            settings.qdrant_collection,
            settings.embedding_model,
            settings.reranker_model if settings.reranker_enabled else "disabled",
            normalize_question(question),
            model_tag or "",
            str(top_n or settings.retrieval_top_n),
            f"{settings.retrieval_score_threshold if score_threshold is None else score_threshold:.4f}",
        ]
    )
    digest = hashlib.sha1(raw.encode("utf-8")).hexdigest()[:20]
    return f"{KEY_PREFIX}:{kb_id}:{epoch}:{digest}"


def _epoch_key(kb_id: str) -> str:
    return f"{KEY_PREFIX}:epoch:{kb_id}"


def kb_epoch(kb_id: str) -> int:
    """读取知识库版本号；Redis 不可用时返回 0（等价于「不缓存」）。"""
    try:
        raw = get_redis().get(_epoch_key(kb_id))
        return int(raw) if raw else 0
    except Exception as exc:  # noqa: BLE001 —— 缓存故障不影响主链路
        log.debug("读取知识库版本失败（缓存降级）：%s", exc)
        return 0


def bump_kb_epoch(kb_id: str) -> None:
    """知识库内容发生变动 → 版本号 +1，使该库所有问答缓存自然失效。

    幂等且安全：失败只写日志，不阻断业务流程（否则 Redis 故障会连带文档导入失败）。
    """
    if not settings.qa_cache_enabled:
        return
    try:
        get_redis().incr(_epoch_key(kb_id))
        log.info("知识库 %s 问答缓存已失效（epoch +1）", kb_id)
    except Exception as exc:  # noqa: BLE001
        log.warning("刷新知识库版本失败：%s", exc)


def lookup(
    kb_id: str,
    question: str,
    model_tag: str = "",
    top_n: int | None = None,
    score_threshold: float | None = None,
) -> dict | None:
    """查缓存；未命中或缓存不可用返回 None。"""
    if not settings.qa_cache_enabled:
        return None
    try:
        key = _cache_key(kb_id, kb_epoch(kb_id), question, model_tag, top_n, score_threshold)
        raw = get_redis().get(key)
        if not raw:
            return None
        payload = json.loads(raw)
        return payload if isinstance(payload, dict) else None
    except Exception as exc:  # noqa: BLE001
        log.debug("读取问答缓存失败（缓存降级）：%s", exc)
        return None


def store(
    kb_id: str,
    question: str,
    model_tag: str,
    answer: str,
    citations: list[dict],
    top_n: int | None = None,
    score_threshold: float | None = None,
) -> None:
    """写缓存（带 TTL）。失败仅记日志。"""
    if not settings.qa_cache_enabled or not answer:
        return
    try:
        key = _cache_key(kb_id, kb_epoch(kb_id), question, model_tag, top_n, score_threshold)
        payload = {
            "answer": answer,
            "citations": citations,
            "model": model_tag,
            "created_at": time.time(),
        }
        get_redis().setex(key, settings.qa_cache_ttl_seconds, json.dumps(payload, ensure_ascii=False))
    except Exception as exc:  # noqa: BLE001
        log.debug("写入问答缓存失败：%s", exc)
