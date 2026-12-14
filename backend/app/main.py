"""FastAPI 应用入口：中间件、统一错误处理、启动初始化。"""

from __future__ import annotations

import logging
import time
import uuid
from contextlib import asynccontextmanager

import anyio.to_thread
from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from app.api.v1 import api_router
from app.core.config import settings
from app.core.db import Base, SessionLocal, engine
from app.core.logging import setup_logging
from app.core.metrics import HTTP_DURATION, HTTP_REQUESTS
from app.core.security import encrypt_secret, hash_password
from app.utils.enums import ModelStatus, Role
from app.utils.errors import ApiError, error_body

setup_logging(level=logging.DEBUG if settings.debug else logging.INFO, fmt=settings.log_format)
logger = logging.getLogger("fazhiyun")


@asynccontextmanager
async def lifespan(app: FastAPI):  # noqa: ARG001
    """启动初始化：建表 → 初始数据 → 组件预热（任一步失败仅告警，不阻断启动）。"""
    # SSE 走同步生成器，一个长回答会占住一个线程；anyio 默认只有 40 个线程，
    # 第 41 个并发问答就开始排队。这里调到可配置值（配合 uvicorn --workers 线性放大）。
    anyio.to_thread.current_default_thread_limiter().total_tokens = settings.thread_pool_size
    logger.info("线程池上限已设为 %d", settings.thread_pool_size)

    try:
        Base.metadata.create_all(bind=engine)
        _seed()
    except Exception as exc:  # noqa: BLE001
        logger.warning("数据库初始化失败（请确认 MySQL 容器已启动）：%s", exc)

    try:
        from app.services.storage import storage
        from app.services.vector_store import vector_store

        vector_store.ensure_collection()
        storage.ensure_bucket()
    except Exception as exc:  # noqa: BLE001
        logger.warning("组件预热失败（不影响启动）：%s", exc)

    # 全文索引后台创建：58k 块建索引要十几秒，不能阻塞启动；
    # 建好之前关键词检索自动降级为 Qdrant 扫描，服务始终可用。
    try:
        from app.services.keyword_index import keyword_index

        keyword_index.build_in_background()
    except Exception as exc:  # noqa: BLE001
        logger.warning("全文索引初始化失败（关键词检索将降级）：%s", exc)

    yield


app = FastAPI(
    title=f"{settings.app_name} API",
    description="法律知识智能问答系统 —— RESTful 接口（文档导入解析 / 知识入库 / 问答检索 / 引用返回 / 知识管理）",
    version="0.1.0",
    docs_url="/docs",
    openapi_url="/openapi.json",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def request_id_middleware(request: Request, call_next):
    """为每个请求分配 request_id，并写入响应头。"""
    request_id = request.headers.get("X-Request-Id") or uuid.uuid4().hex[:16]
    request.state.request_id = request_id
    response = await call_next(request)
    response.headers["X-Request-Id"] = request_id
    return response


def _route_label(request: Request) -> str:
    """用路由模板而非真实路径做标签，避免 /documents/{id} 撑爆标签基数。"""
    route = request.scope.get("route")
    return getattr(route, "path", "unmatched")


@app.middleware("http")
async def metrics_middleware(request: Request, call_next):
    started = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        HTTP_REQUESTS.labels(request.method, _route_label(request), "500").inc()
        raise
    route = _route_label(request)
    HTTP_DURATION.labels(request.method, route).observe(time.perf_counter() - started)
    HTTP_REQUESTS.labels(request.method, route, str(response.status_code)).inc()
    return response


@app.exception_handler(ApiError)
async def api_error_handler(request: Request, exc: ApiError):
    rid = getattr(request.state, "request_id", "")
    return JSONResponse(
        status_code=exc.status_code,
        content=error_body(exc.code, exc.message, rid, exc.details),
    )


@app.exception_handler(RequestValidationError)
async def validation_handler(request: Request, exc: RequestValidationError):
    rid = getattr(request.state, "request_id", "")
    return JSONResponse(
        status_code=422,
        content=error_body(
            "VALIDATION_ERROR", "请求参数校验失败", rid,
            [{"loc": e["loc"], "type": e["type"], "msg": e["msg"]} for e in exc.errors()],
        ),
    )


@app.exception_handler(Exception)
async def unhandled_handler(request: Request, exc: Exception):  # noqa: ANN001
    rid = getattr(request.state, "request_id", "")
    logger.exception("未处理异常 request_id=%s", rid)
    return JSONResponse(
        status_code=500,
        content=error_body("INTERNAL_ERROR", "服务内部错误", rid),
    )


app.include_router(api_router)


@app.get("/metrics", tags=["system"])
def metrics():
    """Prometheus 抓取端点（文本格式，供 scrape）。"""
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.get("/healthz", tags=["system"])
def healthz():
    from app.services.keyword_index import keyword_index

    return {
        "status": "ok",
        "app": settings.app_name,
        "env": settings.app_env,
        "keyword_index": keyword_index.status,
    }


def _seed() -> None:
    from app.models import ModelConfig, User

    db = SessionLocal()
    try:
        if not db.query(User).filter(User.username == settings.admin_username).first():
            db.add(
                User(
                    id="usr_admin",
                    username=settings.admin_username,
                    display_name="系统管理员",
                    password_hash=hash_password(settings.admin_password),
                    role=Role.SYS_ADMIN,
                )
            )
            logger.info("已创建初始管理员：%s", settings.admin_username)

        if db.query(ModelConfig).count() == 0:
            # 首启种子：用 .env 的 DEFAULT_LLM_* 建第一条模型配置。
            # 注意 provider 与 api_key 都要跟着配置走——硬编码 ollama 会导致
            # 「配的是云端模型、种出来的配置却写着本地 Ollama 且没有 Key」。
            provider = settings.default_llm_provider
            seed_key = encrypt_secret(settings.default_llm_api_key) if settings.default_llm_api_key else None
            db.add(
                ModelConfig(
                    id="mdl_default",
                    name=f"默认模型（{settings.default_llm_model}）",
                    provider=provider,
                    base_url=settings.default_llm_base_url,
                    api_key_enc=seed_key,
                    model_name=settings.default_llm_model,
                    temperature=settings.llm_temperature,
                    is_default=True,
                    status=ModelStatus.ACTIVE,
                    last_check_message="尚未执行健康检查",
                )
            )
            logger.info("已创建默认模型配置：%s（%s）", settings.default_llm_model, provider)
        db.commit()
    except Exception:  # noqa: BLE001
        db.rollback()
        logger.exception("初始化数据失败")
    finally:
        db.close()
