"""日志配置：文本（开发可读）与 JSON（生产可采集）两种格式。

为什么需要 JSON：当前 `logging.basicConfig` 输出的是纯文本，
要统计「哪类请求最慢」「某个 request_id 走了哪些环节」只能靠 grep 猜。
JSON 每行一条记录，字段固定，可直接被 Loki / ELK / CloudWatch 消费。
"""

from __future__ import annotations

import json
import logging
import sys

# 会被自动带进 JSON 的上下文字段（通过 logger.info(..., extra={...}) 传入）
_EXTRA_FIELDS = ("request_id", "path", "stage", "latency_ms", "doc_id", "kb_id", "intent")


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict = {
            "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        for key in _EXTRA_FIELDS:
            value = getattr(record, key, None)
            if value is not None:
                payload[key] = value
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def setup_logging(level: int = logging.INFO, fmt: str = "text") -> None:
    """重置 root handler，避免 uvicorn 重复输出。"""
    handler = logging.StreamHandler(sys.stdout)
    if fmt == "json":
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s")
        )
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level)
