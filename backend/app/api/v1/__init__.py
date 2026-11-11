"""API v1 路由聚合。"""

from __future__ import annotations

from fastapi import APIRouter

from app.api.v1 import auth, chat, chunks, documents, knowledge_bases, model_configs, stats

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(auth.router)
api_router.include_router(knowledge_bases.router)
api_router.include_router(documents.router)
api_router.include_router(chunks.router)
api_router.include_router(chat.router)
api_router.include_router(model_configs.router)
api_router.include_router(stats.router)
