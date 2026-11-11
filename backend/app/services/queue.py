"""任务投递：优先走 Celery（Redis 队列）；无可用 Worker 时降级为后台线程。

注意：仅判断"投递是否抛异常"是不够的 —— Redis 可用但没启动 Worker 时，
apply_async 会成功返回，任务却永远躺在队列里没人消费（表现为文档状态卡在 uploaded）。
因此这里显式 ping 一次 Worker，确认有人在消费才走队列。
"""

from __future__ import annotations

import logging
import threading

logger = logging.getLogger(__name__)


def _has_alive_worker(timeout: float = 1.0) -> bool:
    """探测是否存在在线的 Celery Worker。"""
    try:
        from app.workers.celery_app import celery

        replies = celery.control.ping(timeout=timeout)
        return bool(replies)
    except Exception as exc:  # noqa: BLE001
        logger.debug("Worker 探测失败：%s", exc)
        return False


def _run_in_thread(doc_id: str) -> None:
    from app.services.pipeline import process_document_by_id

    threading.Thread(target=process_document_by_id, args=(doc_id,), daemon=True).start()


def enqueue_document(doc_id: str) -> str:
    """投递文档处理任务，返回实际使用的通道（celery | thread）。"""
    if _has_alive_worker():
        try:
            from app.workers.tasks import process_document_task

            process_document_task.apply_async(args=[doc_id], queue="documents")
            return "celery"
        except Exception as exc:  # noqa: BLE001
            logger.warning("Celery 投递失败，降级为后台线程：%s", exc)
    else:
        logger.info("未检测到在线 Worker，文档处理改由后台线程执行：doc_id=%s", doc_id)

    _run_in_thread(doc_id)
    return "thread"
