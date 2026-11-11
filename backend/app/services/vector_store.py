"""向量库：Qdrant 入库、检索与级联清理。

payload 携带出处信息（文档/知识库/条款/页码/原文片段），
用于关键词检索与答案引用回溯（FZY-SRS-001 §5.3 / §5.4）。
"""

from __future__ import annotations

import uuid

from qdrant_client import QdrantClient
from qdrant_client.http import models as qm

from app.core.config import settings


class QdrantStore:
    def __init__(self) -> None:
        self._client: QdrantClient | None = None

    @property
    def client(self) -> QdrantClient:
        if self._client is None:
            self._client = QdrantClient(url=settings.qdrant_url, timeout=30.0)
        return self._client

    # ---------------- 集合 ----------------
    def ensure_collection(self) -> None:
        name = settings.qdrant_collection
        existing = {c.name for c in self.client.get_collections().collections}
        if name in existing:
            return
        self.client.create_collection(
            collection_name=name,
            vectors_config=qm.VectorParams(size=settings.qdrant_vector_size, distance=qm.Distance.COSINE),
        )
        # 为知识库过滤建立 payload 索引
        for field in ("kb_id", "doc_id"):
            self.client.create_payload_index(
                collection_name=name, field_name=field, field_schema=qm.PayloadSchemaType.KEYWORD
            )

    # ---------------- 写入 ----------------
    def upsert_chunks(self, points: list[dict]) -> list[str]:
        """points: [{chunk_id, vector, payload}] → 返回写入的向量 ID 列表。"""
        if not points:
            return []
        self.ensure_collection()
        ids: list[str] = []
        structs: list[qm.PointStruct] = []
        for p in points:
            vid = p.get("vector_id") or str(uuid.uuid4())
            ids.append(vid)
            structs.append(
                qm.PointStruct(
                    id=vid,
                    vector=p["vector"],
                    payload={**p["payload"], "chunk_id": p["chunk_id"], "vector_id": vid},
                )
            )
        self.client.upsert(collection_name=settings.qdrant_collection, points=structs, wait=True)
        return ids

    # ---------------- 检索 ----------------
    def search(
        self,
        vector: list[float],
        kb_id: str,
        limit: int = 20,
        score_threshold: float | None = None,
    ) -> list[dict]:
        self.ensure_collection()
        flt = qm.Filter(
            must=[qm.FieldCondition(key="kb_id", match=qm.MatchValue(value=kb_id))]
        )
        hits = self._query_points(vector, flt, limit, score_threshold)
        out: list[dict] = []
        for hit in hits:
            payload = hit.payload or {}
            out.append({"vector_id": str(hit.id), "score": float(hit.score), **payload})
        return out

    def _query_points(self, vector, flt, limit, score_threshold):  # noqa: ANN001
        """兼容 qdrant-client 新旧 API：新版用 query_points，旧版用 search。"""
        if hasattr(self.client, "query_points"):
            resp = self.client.query_points(
                collection_name=settings.qdrant_collection,
                query=vector,
                query_filter=flt,
                limit=limit,
                score_threshold=score_threshold,
                with_payload=True,
            )
            return list(resp.points)
        return list(  # pragma: no cover - 兼容旧版客户端
            self.client.search(
                collection_name=settings.qdrant_collection,
                query_vector=vector,
                query_filter=flt,
                limit=limit,
                score_threshold=score_threshold,
                with_payload=True,
            )
        )

    def scroll_by_kb(self, kb_id: str, limit: int = 2000) -> list[dict]:
        """按知识库拉取 payload，用于关键词检索与统计。"""
        self.ensure_collection()
        flt = qm.Filter(must=[qm.FieldCondition(key="kb_id", match=qm.MatchValue(value=kb_id))])
        records, _ = self.client.scroll(
            collection_name=settings.qdrant_collection,
            scroll_filter=flt,
            limit=limit,
            with_payload=True,
            with_vectors=False,
        )
        return [{"vector_id": str(r.id), **(r.payload or {})} for r in records]

    # ---------------- 清理 ----------------
    def delete_by_vector_ids(self, vector_ids: list[str]) -> None:
        """按向量 ID 精确删除（用于单个知识块的删除/重建）。"""
        ids = [v for v in vector_ids if v]
        if not ids:
            return
        self.ensure_collection()
        self.client.delete(
            collection_name=settings.qdrant_collection,
            points_selector=qm.PointIdsList(points=ids),
            wait=True,
        )

    def delete_by_doc(self, doc_id: str) -> None:
        self.ensure_collection()
        self.client.delete(
            collection_name=settings.qdrant_collection,
            points_selector=qm.FilterSelector(
                filter=qm.Filter(
                    must=[qm.FieldCondition(key="doc_id", match=qm.MatchValue(value=doc_id))]
                )
            ),
            wait=True,
        )

    def delete_by_kb(self, kb_id: str) -> None:
        self.ensure_collection()
        self.client.delete(
            collection_name=settings.qdrant_collection,
            points_selector=qm.FilterSelector(
                filter=qm.Filter(must=[qm.FieldCondition(key="kb_id", match=qm.MatchValue(value=kb_id))])
            ),
            wait=True,
        )


vector_store = QdrantStore()
