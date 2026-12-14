"""关键词检索：由 MySQL 全文索引（ngram 分词）负责全库初筛，候选交给 BM25 重排。

## 为什么换掉原来的实现

旧实现（`retriever._keyword_search_scroll`）在每次提问时调
`vector_store.scroll_by_kb(kb_id, limit=2000)` 把前 2000 条 payload 拉回进程内算 BM25。
两个问题：

1. **覆盖不全**：知识库「全国现行有效法律」有 58648 块，2000 条只占 3.4%。
   而且 Qdrant `scroll` 不带排序，取的是按 id 顺序的前 2000 条 —— 覆盖哪几部法律
   完全取决于写入顺序，等于随机。所谓「混合检索」的关键词一路名存实亡。
2. **每次查询现场重算**：2000 次 payload 反序列化 + bigram 分词 + 一遍 df 统计，
   全部压在一次问答的延迟里。

## 为什么不用进程内倒排索引

58k 块 × 中文 bigram ≈ 2300 万条 postings，常驻 Python 进程要 150MB~1.3GB，
且每次启动都得把全库文本拉一遍。放进 MySQL 则进程侧零占用，索引由数据库维护。

## 为什么不用 Qdrant 原生稀疏向量

那需要重建 collection 并重灌全部向量（约 30 分钟），而这里要解决的只是
「关键词一路覆盖全库」，不值得动向量库结构。真要做混合检索的最优解再单独评估。

## 索引维护

`ngram` 是 MySQL 8.0 内置解析器（无需 INSTALL PLUGIN），按 ngram_token_size（默认 2）
切分中文，正好等价于原来的字符 bigram 分词。索引在启动时后台创建一次，
创建期间查询自动降级到旧实现，不阻塞、不报错。
"""

from __future__ import annotations

import logging
import threading
import time

from sqlalchemy import text

from app.core.db import engine
from app.core.metrics import KEYWORD_INDEX_READY

logger = logging.getLogger("fazhiyun")

FULLTEXT_INDEX = "ft_chunks_content"
_TABLE = "document_chunks"
_RETRY_INTERVAL = 30.0

_SQL_SEARCH = text(
    """
    SELECT id            AS chunk_id,
           vector_id     AS vector_id,
           content       AS content,
           heading_path  AS heading_path,
           article_no    AS article_no,
           page_no       AS page_no,
           doc_id        AS doc_id,
           MATCH(content) AGAINST(:q IN NATURAL LANGUAGE MODE) AS score
    FROM document_chunks
    WHERE kb_id = :kb
      AND status = 'active'
      AND MATCH(content) AGAINST(:q IN NATURAL LANGUAGE MODE)
    ORDER BY score DESC, id
    LIMIT :lim
    """
)

_SQL_INDEX_EXISTS = text(
    """
    SELECT COUNT(*) FROM information_schema.STATISTICS
    WHERE TABLE_SCHEMA = DATABASE()
      AND TABLE_NAME = :tbl
      AND INDEX_NAME = :idx
    """
)


class KeywordIndex:
    """全库关键词召回。`search()` 返回 None 表示索引不可用，调用方应降级。"""

    def __init__(self) -> None:
        self._ready: bool | None = None
        self._last_attempt = 0.0
        self._last_error = ""
        self._lock = threading.Lock()

    # ---------------- 索引维护 ----------------
    def ensure_index(self, blocking: bool = False) -> bool:
        """确保全文索引存在。blocking=False 时若另一线程正在建索引则立即返回 False。"""
        if self._ready is True:
            return True
        now = time.time()
        if self._ready is False and now - self._last_attempt < _RETRY_INTERVAL:
            return False

        acquired = self._lock.acquire(blocking=blocking)
        if not acquired:
            return False
        try:
            if self._ready is True:
                return True
            self._last_attempt = time.time()
            with engine.connect() as conn:
                exists = conn.execute(
                    _SQL_INDEX_EXISTS, {"tbl": _TABLE, "idx": FULLTEXT_INDEX}
                ).scalar()
                if not exists:
                    started = time.perf_counter()
                    conn.execute(
                        text(
                            f"ALTER TABLE {_TABLE} "
                            f"ADD FULLTEXT INDEX {FULLTEXT_INDEX} (content) WITH PARSER ngram"
                        )
                    )
                    conn.commit()
                    logger.info(
                        "已创建全文索引 %s（%.1fs）", FULLTEXT_INDEX, time.perf_counter() - started
                    )
            self._ready = True
            self._last_error = ""
            KEYWORD_INDEX_READY.set(1)
            return True
        except Exception as exc:  # noqa: BLE001 —— 建索引失败不应影响服务启动
            self._ready = False
            self._last_error = str(exc)
            KEYWORD_INDEX_READY.set(0)
            logger.warning("全文索引不可用，关键词检索将降级为 Qdrant 扫描：%s", exc)
            return False
        finally:
            self._lock.release()

    def build_in_background(self) -> None:
        """启动时调用：后台建索引，不阻塞应用启动。"""
        threading.Thread(
            target=self.ensure_index, kwargs={"blocking": True}, daemon=True, name="fts-index"
        ).start()

    # ---------------- 检索 ----------------
    def search(self, query: str, kb_id: str, limit: int) -> list[dict] | None:
        q = (query or "").strip()
        if not q:
            return []
        if not self.ensure_index(blocking=False):
            return None
        try:
            with engine.connect() as conn:
                rows = conn.execute(
                    _SQL_SEARCH, {"q": q, "kb": kb_id, "lim": max(1, int(limit))}
                ).mappings().all()
        except Exception as exc:  # noqa: BLE001 —— 查询失败按不可用处理，走降级
            logger.warning("全文检索失败，本次降级：%s", exc)
            return None
        # MySQL 的 MATCH 返回 Decimal，而 Candidate.to_dict() 会 round() 后进 json.dumps，
        # Decimal 不可 JSON 序列化 —— 必须在边界上转 float
        return [{**dict(r), "score": float(r["score"] or 0.0)} for r in rows]

    @property
    def status(self) -> dict:
        return {"ready": self._ready, "error": self._last_error, "index": FULLTEXT_INDEX}


keyword_index = KeywordIndex()
