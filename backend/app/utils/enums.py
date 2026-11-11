"""公共枚举与常量（与需求规格说明书 FZY-SRS-001 状态机一致）。"""

from __future__ import annotations


class Role:
    USER = "user"  # 普通用户
    KB_ADMIN = "kb_admin"  # 知识管理员
    SYS_ADMIN = "sys_admin"  # 系统管理员
    AUDITOR = "auditor"  # 审计员

    ALL = {USER, KB_ADMIN, SYS_ADMIN, AUDITOR}


class DocumentStatus:
    UPLOADED = "uploaded"
    PARSING = "parsing"
    PARSED = "parsed"
    CHUNKING = "chunking"
    EMBEDDING = "embedding"
    INDEXED = "indexed"
    FAILED = "failed"

    # 处理流水线的有序阶段（用于失败后从对应环节继续）
    PIPELINE = [PARSING, PARSED, CHUNKING, EMBEDDING, INDEXED]


class ChunkStatus:
    DRAFT = "draft"
    ACTIVE = "active"
    DEPRECATED = "deprecated"


class SessionStatus:
    ACTIVE = "active"
    CLOSED = "closed"
    ARCHIVED = "archived"


class ModelStatus:
    DRAFT = "draft"
    ACTIVE = "active"
    DISABLED = "disabled"


class Provider:
    """三类模型源（统一 OpenAI 兼容协议）。"""

    OLLAMA = "ollama"  # 本地 Ollama（微调模型经 GGUF 导入后也走这里）
    MODELSCOPE = "modelscope"  # 魔搭社区微调模型 API
    CLOUD = "cloud"  # 云端厂商 API Key

    ALL = {OLLAMA, MODELSCOPE, CLOUD}


class SourceType:
    FILE = "file"
    URL = "url"


class JobStatus:
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
