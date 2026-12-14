"""Pydantic 请求/响应模型。"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---------------- 认证 ----------------
class LoginRequest(BaseModel):
    username: str
    password: str


class UserOut(ORMModel):
    id: str
    username: str
    display_name: str
    role: str
    status: str


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


# ---------------- 知识库 ----------------
class KnowledgeBaseCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    description: str = ""
    visibility: str = "private"


class KnowledgeBaseOut(ORMModel):
    id: str
    name: str
    description: str
    owner_id: str
    visibility: str
    status: str
    created_at: datetime


# ---------------- 文档 ----------------
class DocumentOut(ORMModel):
    id: str
    kb_id: str
    source_type: str
    source_ref: str
    title: str
    status: str
    version: int
    quality: str
    error: str | None
    chunk_count: int
    created_at: datetime


class DocumentFromUrl(BaseModel):
    kb_id: str
    url: str
    title: str | None = None


class ChunkOut(ORMModel):
    id: str
    doc_id: str
    content: str
    heading_path: str
    article_no: str | None
    page_no: int | None
    seq: int
    quality: str
    status: str
    vector_id: str = ""
    doc_title: str = ""
    edited: bool = False
    created_at: datetime | None = None
    updated_at: datetime | None = None


class ChunkUpdate(BaseModel):
    """知识块二次编辑：改动内容后由服务端重新向量化并更新向量库。"""

    content: str = Field(min_length=1, description="知识块正文")
    heading_path: str | None = Field(default=None, description="标题层级路径")
    article_no: str | None = Field(default=None, description="条款编号")


class ChunkEditResult(BaseModel):
    chunk: ChunkOut
    reindexed: bool
    message: str


# ---------------- 问答 ----------------
class SessionCreate(BaseModel):
    kb_id: str
    title: str = "新会话"


class SessionOut(ORMModel):
    id: str
    kb_id: str
    title: str
    status: str
    model_config_id: str | None
    created_at: datetime


class MessageOut(ORMModel):
    id: str
    session_id: str
    role: str
    content: str
    citations: list[Any] | None
    model: str
    latency_ms: int | None
    refused: bool
    created_at: datetime
    # 当前用户对该条消息的反馈（1 赞 / -1 踩 / None 未反馈），前端据此回显按钮状态
    rating: int | None = None


class MemorySettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool


class PersonalMemory(BaseModel):
    model_config = ConfigDict(extra="forbid")
    content: str = Field(max_length=800)


class ChatRequest(BaseModel):
    use_memory: bool = True
    session_id: str
    question: str = Field(min_length=1)
    model_config_id: str | None = None
    top_n: int | None = None
    score_threshold: float | None = None
    # 前端「重新生成」用：跳过问答缓存，强制走完整检索+生成链路。
    # 缓存键包含问题本身，同一问题重问必然命中；不给用户一个绕过入口，
    # 对答案不满意就只能换问法或等 TTL 过期。
    bypass_cache: bool = False


class FeedbackCreate(BaseModel):
    rating: int = Field(ge=-1, le=1)
    comment: str = ""
    chunk_id: str | None = None


# ---------------- 模型配置 ----------------
class ModelConfigCreate(BaseModel):
    name: str
    provider: str  # ollama | modelscope | cloud
    base_url: str
    api_key: str | None = None
    model_name: str
    temperature: float = 0.2
    is_default: bool = False


class ModelConfigUpdate(BaseModel):
    name: str | None = None
    provider: str | None = None
    base_url: str | None = None
    api_key: str | None = None
    model_name: str | None = None
    temperature: float | None = None
    is_default: bool | None = None
    status: str | None = None


class ModelConfigOut(BaseModel):
    id: str
    name: str
    provider: str
    base_url: str
    api_key_masked: str
    model_name: str
    temperature: float
    is_default: bool
    status: str
    last_check_ok: bool | None
    last_check_message: str


class HealthCheckOut(BaseModel):
    ok: bool
    message: str
    latency_ms: int | None = None


# ---------------- 统计 ----------------
class DashboardOut(BaseModel):
    documents_total: int
    documents_indexed: int
    documents_failed: int
    chunks_total: int
    sessions_total: int
    messages_total: int
    refusal_rate: float
    feedback_positive: int
    feedback_negative: int
    model_costs: list[dict[str, Any]]
