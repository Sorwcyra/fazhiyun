"""重排：BGE Reranker（OpenAI 兼容风格的 /rerank 接口）。

支持 TEI / Xinference / vLLM 等提供的 rerank 端点；服务不可用时降级为混合召回序。
"""

from __future__ import annotations

import logging

from app.core.config import settings
from app.services.http_client import get_client
from app.services.retriever import Candidate


class RerankerClient:
    def __init__(self) -> None:
        self.enabled = settings.reranker_enabled

    def rerank(self, query: str, candidates: list[Candidate], top_n: int) -> list[Candidate]:
        if not candidates:
            return []
        if not self.enabled:
            return candidates[:top_n]
        try:
            scores = self._remote_rerank(query, [c.content for c in candidates])
        except Exception as exc:  # noqa: BLE001
            logging.getLogger(__name__).warning(
                "重排失败，使用混合召回顺序：%s (%s)", settings.reranker_model, type(exc).__name__
            )
            return candidates[:top_n]

        for idx, score in scores.items():
            if 0 <= idx < len(candidates):
                candidates[idx].rerank_score = score

        ranked = sorted(
            candidates,
            key=lambda c: (c.rerank_score if c.rerank_score is not None else -1.0, c.fused_score),
            reverse=True,
        )
        return ranked[:top_n]

    def health(self) -> tuple[bool, str]:
        if not self.enabled:
            return True, "重排未启用（按混合召回序输出）"
        try:
            self._remote_rerank("健康检查", ["测试文档"])
            return True, f"重排服务可用：{settings.reranker_model}"
        except Exception as exc:  # noqa: BLE001
            return False, f"重排服务不可用：{exc}"

    def _remote_rerank(self, query: str, documents: list[str]) -> dict[int, float]:
        url = settings.reranker_base_url.rstrip("/") + "/rerank"
        headers = {"Content-Type": "application/json"}
        if settings.reranker_api_key and settings.reranker_api_key != "EMPTY":
            headers["Authorization"] = f"Bearer {settings.reranker_api_key}"
        payload = {
            "model": settings.reranker_model,
            "query": query,
            "documents": documents,
            "top_n": len(documents),
        }
        client = get_client(settings.reranker_base_url, timeout=60.0)
        resp = client.post(url, json=payload, headers=headers)
        resp.raise_for_status()
        data = resp.json()

        results = data.get("results") or data.get("data") or []
        out: dict[int, float] = {}
        for item in results:
            idx = item.get("index")
            score = item.get("relevance_score", item.get("score"))
            if idx is not None and score is not None:
                out[int(idx)] = float(score)
        if set(out) != set(range(len(documents))):
            raise ValueError("重排结果未覆盖全部候选文档")
        return out


reranker = RerankerClient()
