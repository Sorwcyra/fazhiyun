"""应用配置：统一由环境变量注入（pydantic-settings）。"""

from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # ---- 应用 ----
    memory_embedding_url: str = "http://127.0.0.1:11434/v1"
    memory_embedding_model: str = "BAAI/bge-small-zh-v1.5"
    openviking_url: str = ""
    openviking_api_key: str = ""
    app_name: str = "法智云"
    app_env: str = "dev"
    debug: bool = True
    secret_key: str = "please-change-this-to-a-random-secret"
    access_token_expire_minutes: int = 1440
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    log_format: str = "text"  # text | json（生产建议 json，便于采集与检索）
    thread_pool_size: int = 200  # anyio 默认只有 40，SSE 长连接会把线程占满

    # ---- 初始化管理员 ----
    admin_username: str = "admin"
    admin_password: str = "admin123"

    # ---- 数据库 / 中间件（Docker 容器） ----
    database_url: str = "mysql+pymysql://fazhiyun:fazhiyun@localhost:3306/fazhiyun?charset=utf8mb4"
    redis_url: str = "redis://localhost:6379/0"
    qdrant_url: str = "http://localhost:6333"
    qdrant_collection: str = "fazhiyun_chunks"
    qdrant_vector_size: int = 1024

    # ---- 对象存储 ----
    minio_endpoint: str = "localhost:9000"
    minio_access_key: str = "minioadmin"
    minio_secret_key: str = "minioadmin"
    minio_bucket: str = "fazhiyun"
    minio_secure: bool = False
    minio_presign_expire_seconds: int = 900

    # ---- 向量化（BGE Embedding，OpenAI 兼容） ----
    embedding_provider: str = "openai_compatible"  # openai_compatible | hash
    embedding_base_url: str = "http://localhost:8080/v1"
    embedding_api_key: str = "EMPTY"
    embedding_model: str = "BAAI/bge-large-zh-v1.5"
    embedding_dim: int = 1024
    embedding_batch_size: int = 32

    # ---- 重排（BGE Reranker） ----
    reranker_enabled: bool = True
    reranker_base_url: str = "http://localhost:8080/v1"
    reranker_api_key: str = "EMPTY"
    reranker_model: str = "BAAI/bge-reranker-v2-m3"

    # ---- 检索 ----
    # 检索：top_k 是重排前的候选池（只影响检索，不进提示词），top_n 是重排后进提示词的条数
    # 2026-10-19 库涨到 5.8 万块后调大：20→50 候选池、5→8 最终条数
    retrieval_top_k: int = 50
    retrieval_top_n: int = 8
    retrieval_score_threshold: float = 0.15

    # ---- 问答缓存（Redis） ----
    # 同一知识库 + 同一问题的重复提问直接复用答案；知识库任何变动都会使旧缓存自然失效。
    # Redis 故障时自动降级为不缓存，不影响主链路。
    qa_cache_enabled: bool = True
    qa_cache_ttl_seconds: int = 21600  # 6 小时

    # ---- 默认模型源 ----
    # ⚠️ 这四项只在两种情况下生效：① 数据库里没有任何「active + 默认」的模型配置时兜底；
    #    ② 全新数据库首启动时用它种出第一条模型配置。日常以「模型配置」页/数据库为准。
    #    修改 .env 的 DEFAULT_LLM_* 时，最好与实际在用的模型保持一致，避免误导。
    default_llm_provider: str = "cloud"
    default_llm_base_url: str = "https://api.siliconflow.cn/v1"
    default_llm_api_key: str = "EMPTY"
    default_llm_model: str = "deepseek-ai/DeepSeek-V4.1-Flash"
    llm_temperature: float = 0.2
    llm_timeout_seconds: int = 120
    # 单次生成上限。小模型（如 Ling-flash）在长输出时容易退化（无限重复刷屏），必须设上限。
    llm_max_tokens: int = 1024

    # ---- 上传 ----
    max_upload_mb: int = 50
    allowed_extensions: str = "pdf,html,htm,md,markdown,txt"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def allowed_extension_set(self) -> set[str]:
        return {e.strip().lower().lstrip(".") for e in self.allowed_extensions.split(",") if e.strip()}

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
