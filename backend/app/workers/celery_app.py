"""Celery 应用：文档处理任务队列（Redis 作为 broker 与 backend）。"""

from __future__ import annotations

from celery import Celery

from app.core.config import settings

celery = Celery(
    "fazhiyun",
    broker=settings.redis_url,
    backend=settings.redis_url,
    include=["app.workers.tasks"],
)

celery.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="Asia/Shanghai",
    enable_utc=False,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    task_default_queue="documents",
    task_routes={"app.workers.tasks.process_document_task": {"queue": "documents"}},
)
