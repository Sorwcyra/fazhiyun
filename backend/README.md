# fazhiyun-backend

法智云——法律知识智能问答系统 后端服务（FastAPI）。

- 依赖管理：**uv**（`pyproject.toml` + `uv.lock`）
- 数据与中间件：**Docker 容器**（MySQL / Redis / Qdrant / MinIO）

## 本地运行

```bash
# 1) 启动依赖服务（项目根目录）
docker compose up -d mysql redis qdrant minio

# 2) 安装依赖
uv sync

# 3) 配置环境变量
cp ../.env.example ../.env   # 按需修改

# 4) 启动 API
uv run uvicorn app.main:app --reload --port 8000

# 5) 启动异步 Worker（可选；未启动时导入任务自动降级为后台线程）
uv run celery -A app.workers.celery_app.celery worker -l info -Q documents
```

接口文档：http://localhost:8000/docs
