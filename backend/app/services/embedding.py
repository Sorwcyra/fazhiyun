"""向量化：BGE Embedding，统一走 OpenAI 兼容协议。

- provider=openai_compatible：对接任意 OpenAI 兼容向量服务
  （vLLM / Infinity / Xinference / Ollama / 云端厂商），模型默认 BAAI/bge-large-zh-v1.5。
- provider=hash：开发联调兜底（确定性哈希向量），不依赖外部模型服务。
"""

from __future__ import annotations

import hashlib
import math

from app.core.config import settings
from app.services.http_client import get_client


class EmbeddingClient:
    def __init__(self) -> None:
        self.provider = settings.embedding_provider
        self.dim = settings.embedding_dim

    # ---------------- 对外接口 ----------------
    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        if self.provider == "hash":
            return [self._hash_embed(t) for t in texts]

        vectors: list[list[float]] = []
        batch = max(1, settings.embedding_batch_size)
        for i in range(0, len(texts), batch):
            vectors.extend(self._remote_embed(texts[i : i + batch]))
        return vectors

    def embed_query(self, text: str) -> list[float]:
        return self.embed_texts([text])[0]

    def health(self) -> tuple[bool, str]:
        if self.provider == "hash":
            return True, "hash 兜底向量（开发模式）"
        try:
            vec = self._remote_embed(["健康检查"])
            return True, f"向量服务可用，维度 {len(vec[0])}"
        except Exception as exc:  # noqa: BLE001
            return False, f"向量服务不可用：{exc}"

    # ---------------- 远程（OpenAI 兼容） ----------------
    def _remote_embed(self, texts: list[str]) -> list[list[float]]:
        url = settings.embedding_base_url.rstrip("/") + "/embeddings"
        headers = {"Content-Type": "application/json"}
        if settings.embedding_api_key and settings.embedding_api_key != "EMPTY":
            headers["Authorization"] = f"Bearer {settings.embedding_api_key}"
        payload = {"model": settings.embedding_model, "input": texts}
        # 复用连接池：批量导入时每批都新建 client 会丢掉 keep-alive，
        # 本机地址还会被系统代理 MITM（见 http_client 模块说明）
        client = get_client(settings.embedding_base_url, timeout=60.0)
        resp = client.post(url, json=payload, headers=headers)
        resp.raise_for_status()
        data = resp.json()
        # 兼容 OpenAI 响应结构
        items = sorted(data.get("data", []), key=lambda x: x.get("index", 0))
        vectors = [item["embedding"] for item in items]
        if len(vectors) != len(texts) or any(len(v) != self.dim for v in vectors):
            raise ValueError(f"嵌入返回数量或维度异常，预期 {len(texts)} 个 {self.dim} 维向量")
        return vectors

    # ---------------- 本地兜底 ----------------
    def _hash_embed(self, text: str) -> list[float]:
        """确定性哈希向量：按字符 bigram 投桶，L2 归一化。仅用于开发联调。"""
        vec = [0.0] * self.dim
        text = text.strip()
        if not text:
            return vec
        tokens = [text[i : i + 2] for i in range(max(1, len(text) - 1))]
        for tok in tokens:
            h = int(hashlib.md5(tok.encode("utf-8")).hexdigest(), 16)
            vec[h % self.dim] += 1.0
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]


embedding_client = EmbeddingClient()
