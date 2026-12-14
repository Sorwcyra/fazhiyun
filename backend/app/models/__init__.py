"""SQLAlchemy ORM 模型（对应 FZY-SRS-001 第 7 章 数据设计）。"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base
from app.utils.enums import (
    ChunkStatus,
    DocumentStatus,
    JobStatus,
    ModelStatus,
    Provider,
    Role,
    SessionStatus,
    SourceType,
)


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now(), nullable=False
    )


class User(Base, TimestampMixin):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    display_name: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    password_hash: Mapped[str] = mapped_column(String(128), nullable=False)

    @property
    def role(self) -> str:
        return Role.SYS_ADMIN if self._role == Role.SYS_ADMIN else Role.USER

    @role.setter
    def role(self, value: str) -> None:
        if value not in Role.ALL:
            raise ValueError("非法角色")
        self._role = value

    _role: Mapped[str] = mapped_column("role", String(20), default=Role.USER, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="active", nullable=False)


class KnowledgeBase(Base, TimestampMixin):
    __tablename__ = "knowledge_bases"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    owner_id: Mapped[str] = mapped_column(String(40), ForeignKey("users.id"), index=True, nullable=False)
    visibility: Mapped[str] = mapped_column(String(20), default="private", nullable=False)  # private|shared
    status: Mapped[str] = mapped_column(String(20), default="active", nullable=False)  # active|maintaining

    documents: Mapped[list[Document]] = relationship(back_populates="knowledge_base")


class Document(Base, TimestampMixin):
    __tablename__ = "documents"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    kb_id: Mapped[str] = mapped_column(
        String(40), ForeignKey("knowledge_bases.id"), index=True, nullable=False
    )
    source_type: Mapped[str] = mapped_column(String(10), default=SourceType.FILE, nullable=False)
    source_ref: Mapped[str] = mapped_column(String(1024), default="", nullable=False)  # 对象存储 key 或 URL
    title: Mapped[str] = mapped_column(String(256), default="", nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), default=DocumentStatus.UPLOADED, index=True, nullable=False
    )
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    quality: Mapped[str] = mapped_column(String(20), default="ok", nullable=False)  # ok|degraded
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[str] = mapped_column(String(40), nullable=False)
    chunk_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    knowledge_base: Mapped[KnowledgeBase] = relationship(back_populates="documents")


class DocumentChunk(Base, TimestampMixin):
    __tablename__ = "document_chunks"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    doc_id: Mapped[str] = mapped_column(String(40), ForeignKey("documents.id"), index=True, nullable=False)
    kb_id: Mapped[str] = mapped_column(String(40), index=True, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    heading_path: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    article_no: Mapped[str | None] = mapped_column(String(32), nullable=True)
    page_no: Mapped[int | None] = mapped_column(Integer, nullable=True)
    seq: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    quality: Mapped[str] = mapped_column(String(20), default="ok", nullable=False)
    status: Mapped[str] = mapped_column(String(20), default=ChunkStatus.ACTIVE, index=True, nullable=False)
    vector_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)


Index("ix_chunks_kb_status", DocumentChunk.kb_id, DocumentChunk.status)


class ChatSession(Base, TimestampMixin):
    __tablename__ = "chat_sessions"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(40), index=True, nullable=False)
    kb_id: Mapped[str] = mapped_column(String(40), index=True, nullable=False)
    title: Mapped[str] = mapped_column(String(256), default="新会话", nullable=False)
    status: Mapped[str] = mapped_column(String(20), default=SessionStatus.ACTIVE, nullable=False)
    model_config_id: Mapped[str | None] = mapped_column(String(40), nullable=True)


class ChatMessage(Base, TimestampMixin):
    __tablename__ = "chat_messages"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    session_id: Mapped[str] = mapped_column(
        String(40), ForeignKey("chat_sessions.id"), index=True, nullable=False
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)  # user|assistant
    content: Mapped[str] = mapped_column(Text, nullable=False)
    citations: Mapped[list | None] = mapped_column(JSON, nullable=True)
    model: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    token_usage: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    refused: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class Feedback(Base, TimestampMixin):
    __tablename__ = "feedback"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    message_id: Mapped[str] = mapped_column(String(40), index=True, nullable=False)
    user_id: Mapped[str] = mapped_column(String(40), nullable=False)
    rating: Mapped[int] = mapped_column(Integer, nullable=False)  # 1 点赞 / -1 点踩
    comment: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    chunk_id: Mapped[str | None] = mapped_column(String(40), nullable=True)


class ModelConfig(Base, TimestampMixin):
    __tablename__ = "model_configs"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    provider: Mapped[str] = mapped_column(String(20), default=Provider.OLLAMA, nullable=False)
    base_url: Mapped[str] = mapped_column(String(512), nullable=False)
    api_key_enc: Mapped[str | None] = mapped_column(String(512), nullable=True)  # 加密存储
    model_name: Mapped[str] = mapped_column(String(128), nullable=False)
    temperature: Mapped[float] = mapped_column(Float, default=0.2, nullable=False)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default=ModelStatus.ACTIVE, nullable=False)
    last_check_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_check_ok: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    last_check_message: Mapped[str] = mapped_column(String(512), default="", nullable=False)


class ProcessingJob(Base, TimestampMixin):
    __tablename__ = "processing_jobs"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    doc_id: Mapped[str] = mapped_column(String(40), index=True, nullable=False)
    stage: Mapped[str] = mapped_column(String(20), default=DocumentStatus.PARSING, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default=JobStatus.PENDING, nullable=False)
    retry_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)


class AuditEvent(Base, TimestampMixin):
    __tablename__ = "audit_events"

    id: Mapped[str] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    actor: Mapped[str] = mapped_column(String(40), default="", nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    object_type: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    object_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    trace_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    detail: Mapped[dict | None] = mapped_column(JSON, nullable=True)


__all__ = [
    "User",
    "KnowledgeBase",
    "Document",
    "DocumentChunk",
    "ChatSession",
    "ChatMessage",
    "Feedback",
    "ModelConfig",
    "ProcessingJob",
    "AuditEvent",
]
