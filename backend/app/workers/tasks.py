"""Celery 任务：文档处理（解析 → 切块 → 向量化 → 入库）。"""

from __future__ import annotations

from app.services.pipeline import process_document_by_id
from app.workers.celery_app import celery


@celery.task(
    name="app.workers.tasks.process_document_task",
    bind=True,
    max_retries=3,
    default_retry_delay=10,
)
def process_document_task(self, doc_id: str) -> dict:  # noqa: ANN001
    try:
        process_document_by_id(doc_id)
    except Exception as exc:  # noqa: BLE001
        raise self.retry(exc=exc) from exc
    return {"doc_id": doc_id, "status": "done"}
