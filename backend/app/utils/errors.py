"""统一错误结构：code / message / details / request_id / timestamp。"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any


class ApiError(Exception):
    """业务异常，统一映射为标准错误响应。"""

    def __init__(
        self,
        code: str,
        message: str,
        status_code: int = 400,
        details: Any = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details


def error_body(code: str, message: str, request_id: str, details: Any = None) -> dict:
    return {
        "code": code,
        "message": message,
        "details": details,
        "request_id": request_id,
        "timestamp": datetime.now(UTC).isoformat(),
    }


# 常用错误
def not_found(what: str = "资源") -> ApiError:
    return ApiError("NOT_FOUND", f"{what}不存在", status_code=404)


def forbidden(msg: str = "无权访问该资源") -> ApiError:
    return ApiError("FORBIDDEN", msg, status_code=403)


def unauthorized(msg: str = "未认证或凭证已失效") -> ApiError:
    return ApiError("UNAUTHORIZED", msg, status_code=401)


def bad_request(msg: str, details: Any = None) -> ApiError:
    return ApiError("BAD_REQUEST", msg, status_code=400, details=details)


def conflict(msg: str) -> ApiError:
    return ApiError("CONFLICT", msg, status_code=409)
