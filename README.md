# 法智云 —— 法律知识智能问答系统

面向**法规条文、法律术语、案例评析、政务咨询**场景的法律知识智能问答系统。
文档导入 → 结构化解析 → 法律语义切块 → BGE 向量化 + Qdrant 入库 →
**向量与关键词混合检索 + BGE Reranker 重排 + 答案引用溯源**，生成侧可切换
云端 API / 本地 Ollama / **自研法律微调模型（Qwen2.5-7B + LoRA）**。

> 配套文档：《法智云——法律知识智能问答系统 需求规格说明书》（文档编号 FZY-SRS-001）
> 本仓库为其工程实现，接口与状态机严格对齐该规格说明书。
>
> 微调模型已开源发布：[**sorwcyra/fzy-law-7b**](https://www.modelscope.cn/models/sorwcyra/fzy-law-7b)
> （Qwen2.5-7B-Instruct + 两阶段 LoRA，DISC-Law-SFT 数据集，详见第 4.1 节）

---

## 1. 技术栈

| 层 | 技术 |
|---|---|
| 后端 | Python · FastAPI · SQLAlchemy 2.0 · Celery |
| 前端 | Vue 3 · Vite · Vue Router · Axios（SSE 流式问答） |
| 数据 | MySQL（业务）· Qdrant（向量）· MinIO（对象存储）· Redis（缓存/队列） |
| AI | LangChain · BGE Embedding · BGE Reranker · Ollama / 魔搭社区微调模型 API / 云端厂商 API Key |
| 微调 | LoRA（peft）· transformers Trainer · 样本打包（packing）· Qwen2.5-7B-Instruct 基座 |
| 依赖与部署 | **uv**（Python 依赖）· **Docker Compose**（数据库与中间件容器化） |

## 2. 目录结构

```
fazhiyun/
├── backend/                     # FastAPI 后端（uv 管理）
│   ├── app/
│   │   ├── main.py              # 应用入口（中间件 / 统一错误 / lifespan 初始化）
│   │   ├── core/                # config · db · security · redis
│   │   ├── models/              # SQLAlchemy 模型（10 张表，对应 SRS 第 7 章）
│   │   ├── schemas/             # Pydantic 请求/响应模型
│   │   ├── api/v1/              # 路由：auth · knowledge_bases · documents · chat · model_configs · stats
│   │   ├── services/            # parser · chunker · embedding · vector_store · retriever
│   │   │                        #   · reranker · llm_gateway · citation · rag · pipeline · storage
│   │   └── workers/             # Celery 应用与文档处理任务
│   ├── tests/                   # 单元测试（解析 / 切块 / 检索分词 / 引用）
│   ├── pyproject.toml           # uv 依赖清单
│   └── Dockerfile
├── frontend/                    # Vue3 前端
│   └── src/views/               # Login · Chat · KnowledgeBases · Documents · ModelConfigs · Dashboard
├── deploy/                      # 微调与部署脚本
│   ├── train_sft_amd.py         # 两阶段 LoRA 训练脚本（packing + 断点续训）
│   ├── merge_lora.py            # 合并 adapter 为独立模型
│   ├── verify_chat.py           # 训后对话验证
│   └── studio/                  # 创空间应用（OpenAI 兼容 + 对话页）
├── docker-compose.yml           # MySQL / Redis / Qdrant / MinIO（应用本地手工启动）
├── .env.example
└── README.md
```

## 3. 快速开始

数据库与中间件走容器，应用本地手工启动（共三步，约 1 分钟）。

```bash
cp .env.example .env          # 按需修改配置

# 1) 起数据库与中间件（MySQL / Redis / Qdrant / MinIO 四个容器）
docker compose up -d

# 2) 后端（uv）
cd backend
uv sync                                                       # 首次安装依赖
uv run uvicorn app.main:app --host 127.0.0.1 --port 18000      # 启动 API
#    可选：文档处理异步 Worker（不起也能用，此时文档处理走后台线程兜底）
uv run celery -A app.workers.celery_app.celery worker -l info -Q documents

# 3) 前端（另开一个终端）
cd frontend
npm install              # 首次
npm run dev              # http://localhost:5173
```

> ⚠️ **后端默认单进程，不要随手加 `--workers`。**
> SSE 走同步生成器，一个长回答占住一个线程，所以启动时会把 anyio 线程池从默认的 40
> 调到 `THREAD_POOL_SIZE`（默认 200）——单进程就足以支撑 200 个并发问答。
>
> 多 worker 会让 **Prometheus 指标失真**：每个进程各自维护 Counter，`/metrics`
> 被抓取时只命中其中一个进程，计数直接少算。真要开多 worker，必须改用
> `prometheus_client` 的多进程模式（`PROMETHEUS_MULTIPROC_DIR` + `MultiProcessCollector`），
> 当前代码未启用。

启动后：

| 服务 | 地址 |
|---|---|
| 前端页面 | http://localhost:5173 |
| 后端接口文档（Swagger） | http://localhost:18000/docs |
| 后端健康检查 | http://localhost:18000/healthz |
| MinIO 控制台 | http://localhost:19001（minioadmin / minioadmin） |
| Qdrant 面板 | http://localhost:6333/dashboard |

默认管理员：**admin / admin123**（首次启动自动创建）。

> 宿主机端口可在 `.env` 覆盖：`BACKEND_PORT`（后端）、`MYSQL_PORT`、`REDIS_PORT`、`QDRANT_PORT`、`MINIO_PORT` 等。
> 前端通过 `frontend/.env.local` 的 `VITE_API_TARGET` 把 `/api` 代理到后端，默认 `http://127.0.0.1:18000`。

> 未启动 Celery Worker 时，文档导入任务会自动降级为**后台线程**执行，便于本地联调。

### 3.3 常见问题（Windows）

**① 登录/接口报 500 或 502**

前端 `/api` 由 Vite 代理到后端，默认目标是 `http://localhost:8000`。若后端跑在别的端口
（例如 8000 被占用、或落在 Windows 保留端口区间），需在 `frontend/.env.local` 指定：

```bash
VITE_API_TARGET=http://127.0.0.1:18000
VITE_DEV_PORT=5173
```

**改完必须重启 `npm run dev`**（代理目标在启动时读取，热更新不会生效）。

**② 端口无法绑定（`bind: An attempt was made to access a socket in a way forbidden by its access permissions`）**

说明该端口落在 Windows 的排除端口区间。查看：

```bash
netsh interface ipv4 show excludedportrange protocol=tcp
```

换一个不在区间内的端口即可（本项目所有宿主机端口都可用 `.env` 覆盖：`MYSQL_PORT`、
`REDIS_PORT`、`MINIO_PORT`、`BACKEND_PORT`、`FRONTEND_PORT`）。

**③ 代理目标写 `localhost` 仍连不上**

Windows 下 `localhost` 可能优先解析到 IPv6 `::1`，而 Uvicorn 默认只绑 IPv4 回环。
代理目标请显式写 `127.0.0.1`（如上例），或启动后端时加 `--host 0.0.0.0`。

**④ 本机已有其他 MySQL/Redis 占用 3306/6379**

本项目的容器与卷使用独立项目名 `fzy`，不会与其他项目冲突；把 `.env` 里的
`MYSQL_PORT` / `REDIS_PORT` 改成空闲端口即可。

## 4. 三类模型源接入（统一 OpenAI 兼容协议）

管理后台「模型配置」可新增 / 切换 / 健康检查，切换后新会话即时生效。
也可用命令行切换（自动改 `status` + `is_default` 并做一次真实生成冒烟）：

```bash
cd backend
uv run python scripts/switch_model.py --list              # 看现有模型配置
uv run python scripts/switch_model.py --model deepseek   # 模糊匹配 + 切换 + 冒烟验证
```

> ⚠️ **切换必须同时改 `status=active` 和 `is_default=true`**——`resolve_client` 只认
> 「active + 默认」两条同时满足，历史上多次出现只改一个导致切换"成功"但实际没生效，
> 上面的脚本已把两步锁在一起。
>
> ⚠️ **慎选推理型模型当默认**：推理模型的 token 会花在 `reasoning_content` 上，
> 预算吃紧时正式 `content` 直接为空（Xing4.0-29B 就这样废掉过）。
> `llm_gateway.stream()` 已有「空答案即抛错」防护，切换时务必看冒烟结果。

| 模型源 | 说明 | 接入方式 |
|---|---|---|
| **本地 Ollama** | 私有化部署；**自研微调模型即走这一条**（GGUF 导入） | `base_url=http://localhost:11434/v1`，`api_key` 任意 |
| **魔搭社区微调模型 API** | 自研微调模型以云服务形式提供 | 配置 `base_url / api_key / model` 即可生效，无需改动业务代码 |
| **云端厂商 API Key** | 第三方云端大模型 | 配置 `base_url` + `api_key`，服务端代理调用 |

> ⚠️ **本机地址自动绕过系统代理**：`llm_gateway` 检测到 `127.0.0.1 / localhost` 时会用
> `httpx.Client(trust_env=False)`，避免 `HTTP_PROXY` 把本地 Ollama 请求也转发到代理导致连接失败。
> 云端 API 仍照常走代理。

### 4.1 自研法律微调模型（已训练并接入）

| 项 | 值 |
|---|---|
| 模型 | [sorwcyra/fzy-law-7b](https://www.modelscope.cn/models/sorwcyra/fzy-law-7b)（Qwen2.5-7B-Instruct + LoRA r=16/alpha=32/all-linear） |
| 数据 | DISC-Law-SFT：Pair 子集 60,000 条 + Triplet 子集 16,000 条 |
| 训练 | 两阶段：① Pair 1 epoch（1,998 step，loss 0.55~0.64）② Triplet 续训 1 epoch（753 step，loss 0.408） |
| 硬件 | AMD Instinct MI300X（ROCm 7.2 / PyTorch 2.12），样本打包训练，吞吐 3,190 token/s |
| 部署 | GGUF Q4_K_M（4.4GB）导入 Ollama，或 vLLM 直起 OpenAI 兼容接口 |

**为什么分两阶段**：只用 Pair 训练时回答专业但**不会主动标注条款**（3 条测试 0/3）；
补训 Triplet（法条 + 案情 → 带条款回答）后，RAG 形态下**3/3 正确标注条款**，与引用溯源机制对齐。

**接入方式（本地 Ollama）**：

```bash
# 1) 从魔搭拉取模型并转换（或直接使用已转好的 GGUF）
modelscope download --model sorwcyra/fzy-law-7b --local_dir ./fzy-law-7b

# 2) GGUF 转换 + 量化（llama.cpp）
python convert_hf_to_gguf.py ./fzy-law-7b --outfile fzy-law-f16.gguf --outtype f16
llama-quantize fzy-law-f16.gguf fzy-law-q4.gguf Q4_K_M

# 3) 导入 Ollama（Modelfile 里带 Qwen 对话模板 + 咨询助手 SYSTEM 约束）
ollama create fzy-law-q4 -f Modelfile

# 4) 模型配置页新增：provider=本地 Ollama, base_url=http://localhost:11434/v1,
#    model=fzy-law-q4, api_key 任意；设为默认
```

**实测表现**（本地 RTX 3050 4G + CPU 混合，约 10 token/s）：

| 问题 | 结果 |
|---|---|
| 学位评定委员会履行哪些职责 | 检索 8 条（学位法第九条，重排 0.9919）→ 完整列出六项职责并标注（第九条），16~26 秒 |
| 借条和欠条有什么区别 | 知识库无对应条文 → **正确拒答**，不编造 |

> ⚠️ **裸调模型 ≠ 产品表现**：直接用 `ollama run` 提问时只有模型自带约束，可能出现
> 「判决书口吻」或条款臆造；走本系统链路时，`SYSTEM_PROMPT`（只依据参考资料作答、条号必须原样复述、
> 资料不足即拒答）+ RAG 注入法条会把这些压住。验证效果请在页面上提问，不要裸调。
>
> ⚠️ Ollama 闲置会把模型从显存卸载，**演示前先问一句预热**，避免首个问题等 20 秒以上。

## 5. 向量化与重排服务

BGE 模型以 **OpenAI 兼容协议**接入，任意兼容服务均可（vLLM / Infinity / Xinference / Ollama）：

```bash
# 示例：本地起一个 BGE 向量 + 重排服务（任选其一）
# .env 中配置：
EMBEDDING_BASE_URL=http://localhost:8080/v1
EMBEDDING_MODEL=BAAI/bge-large-zh-v1.5
EMBEDDING_DIM=1024
RERANKER_BASE_URL=http://localhost:8080/v1
RERANKER_MODEL=BAAI/bge-reranker-v2-m3
```

> 开发联调若暂无向量服务：将 `EMBEDDING_PROVIDER` 设为 `hash`（确定性哈希向量兜底，**仅供联调，不用于生产**）。

## 6. 核心接口

| 方法 | 路径 | 用途 |
|---|---|---|
| POST | `/api/v1/auth/login` | 登录（JWT） |
| GET/POST | `/api/v1/knowledge-bases` | 知识库列表 / 创建 |
| POST | `/api/v1/knowledge-bases/{id}/reindex` | 重建索引 |
| POST | `/api/v1/documents/upload` | 文件导入（PDF/HTML/MD/TXT） |
| POST | `/api/v1/documents/from-url` | 网页导入 |
| GET | `/api/v1/documents` | 文档列表与状态 |
| POST | `/api/v1/documents/{id}/reprocess` | 重试失败环节 |
| DELETE | `/api/v1/documents/{id}` | 删除文档（级联清理解析产物/知识块/向量/对象存储） |
| GET | `/api/v1/knowledge-bases/{id}/chunks` | 知识块列表 |
| POST | `/api/v1/chat/completions` | **问答（SSE 流式）** |
| GET | `/api/v1/chat/sessions/{id}/messages` | 会话消息历史 |
| POST | `/api/v1/chat/messages/{id}/feedback` | 点赞 / 点踩反馈 |
| GET/POST/PUT/DELETE | `/api/v1/model-configs` | 模型配置管理 |
| POST | `/api/v1/model-configs/{id}/health-check` | 模型健康检查 |
| GET | `/api/v1/stats/dashboard` | 运行与质量指标 |

### SSE 事件协议

```
event: retrieval   data: {"candidates": N, "passed": M, "items": [...]}
event: citation    data: {"citations": [{"index":1,"doc_title":"…","article_no":"第一条",…}]}
event: message     data: {"delta": "增量文本"}
event: done        data: {"refused": false, "citations": [...], "latency_ms": 1234, "model": "ollama:qwen2.5:7b"}
event: error       data: {"message": "…"}
```

**拒答机制**：检索结果全部低于相关度阈值时，返回明确拒答文本，**不编造内容**；
答案必须携带**条文编号**引用（如（第七十五条）），由后端按条号**确定性**映射回知识块，
映射不上时给出提示、绝不猜测对应关系（杜绝模型自分配 `[n]` 序号的串号问题）。

## 7. 法律知识数据导入（RAG 线）

两个数据源，都已接入自动导入；产出都走完整入库链路（解析 → 按条切块 → 向量化 → Qdrant）。

### 7.1 采样版（ModelScope · Panda233/china_legal_articles_samples）

259 部法律的条文抽样（1000 条），适合快速起一个能用的库：

```bash
cd backend

# 先看仓库里到底有什么文件（避免瞎猜文件名）
uv run python scripts/import_modelscope.py \
    --dataset Panda233/china_legal_articles_samples --list

# 自动下载并导入
uv run python scripts/import_modelscope.py \
    --dataset Panda233/china_legal_articles_samples \
    --file law_item.jsonl --kb "中国法律条文库"

# 用本地已下载的 jsonl（免下载）
uv run python scripts/import_modelscope.py \
    --local data/datasets/xxx.jsonl --schema law_article --kb "中国法律条文库"

# 只看转换结果，不入库
uv run python scripts/import_modelscope.py --local ... --kb X --dry-run
```

| 参数 | 说明 |
|---|---|
| `--dataset` / `--file` | 数据集 ID 与仓库内文件名（首次下载后缓存到 `data/datasets/`；子目录需给完整路径） |
| `--source` | `modelscope`（默认）｜`hf`（HuggingFace，公开仓库匿名可下，gated 仓库需 `HF_TOKEN`） |
| `--list` | 只列举 ModelScope 仓库**根目录**（只读，不下载不入库） |
| `--local` | 本地 jsonl 路径，跳过下载 |
| `--schema` | `law_article`（法条）｜`ft_qa`（问答） |
| `--kb` | 目标知识库名，不存在则自动创建（shared 可见性） |
| `--limit` / `--force` / `--dry-run` | 只处理前 N 个文档 / 强制重导 / 只转换不入库 |

> ⚠️ **接口现状（2026-10-17 实测）**：ModelScope 旧式「列根目录」接口已失效（404），文件下载正常；
> `/repo/tree` **只能列根目录**，子目录内容无法公开列举。下载 404 时脚本会自动列出现有文件便于判断。
> **`Robin021/DISC-Law-SFT` 是空壳**（仅 3 个元数据文件，数据文件 404）；微调使用的是
> **`AI-ModelScope/DISC-Law-SFT`** 镜像（Pair 326MB / Triplet 50MB，实测可下）。

**转换设计**：输出 Markdown 时让每条条文**以「第X条」开头单独成行**，这样结构化解析器能识别条款边界、
切块器按条款聚合，`article_no` 与 `heading_path` 才能在检索结果里正确回显。

**已处理的数据坑**：少数行把 `title` 写成 `text`；`contents` 常自带条号前缀（直接拼接会重复）。

**实测检索效果**（接入 SiliconFlow `bge-m3` + `bge-reranker-v2-m3` 后，9 月 16 日实测）：

- 问「申请商标注册可以自行办理吗？」→ 命中 **商标法第十八条**，答「可以自行办理；外国人应当委托代理机构」
- 问「长江保护法对生态保护有什么要求？」→ 命中 **长江保护法第七十五条**，并正确区分了乡村振兴促进法、青藏高原生态保护法
- 问「未成年人父母不得实施哪些行为？」→ 语料无直接反面列举时**明确说明并只从正面义务作答**，未编造
- 同一问题两次提问的引用不再串号（引用按条号确定性映射，见 `法智云_引用溯源修复验证报告.md`）

### 7.2 完整版（HuggingFace · senry5433/china-effective-laws-regulations，CC0 公共领域）

「全国现行法律法规合集」——**现行有效的法律 / 行政法规 / 司法解释 / 监察法规 / 地方法规全文**。
parquet 格式，一行 = 一部法律的一条条文（天然就是一知识块），字段与引用溯源机制直接对齐
（`article_no_cn` → 条号，`chapter` → 章，`status` → 现行有效）。

| 类别 | 条文数 | 法律数 |
|---|---|---|
| 法律 | 37250 | 342 |
| 行政法规 | 23309 | 587 |
| 司法解释 | 9071 | 362 |
| 监察法规 | 347 | 2 |
| 地方法规 | — | （85 MB，二期可选） |

```bash
cd backend
uv run python scripts/import_hf_laws.py --list                       # 看本地已有各类规模
uv run python scripts/import_hf_laws.py --category 法律 --limit 20    # 先小批验证
uv run python scripts/import_hf_laws.py --category 法律               # 全量导入（一部法律一文档）
```

**导入时自动处理的数据坑**（实测，法律类 37250 行里约 30% 受影响）：该数据集把同一部法律的
**多个修订版拼在一起**——同一（法律名, 条号）会出现多行，其中 4862 行完全重复、6432 行是不同修订版的
冲突文本（如专利法第七十一条，2008 版讲"泄露国家秘密"、2020 版讲"侵权赔偿"）。导入器按
`filename_date` 取**最新修订版**（`sort_values + drop_duplicates`），这才是"现行有效"的含义，
同时保证同一条号只对应一个知识块——否则引用溯源会拿不准。

**当前入库结果**（知识库「全国现行有效法律」`kb_f01657bcaa8a470badbc`）：

| 类别 | 文档数 | 条文件数 | 去重情况 |
|---|---|---|---|
| 法律 | 342 | 25956 | 37250 → 25956（剔重 11294） |
| 行政法规 | 587 | 23174 | 23309 → 23174（剔重 135） |
| 司法解释 | 362 | 9047 | 9071 → 9047（剔重 24） |
| 监察法规 | 2 | 347 | 347 → 347 |
| **合计** | **1293** | **58648 块** | 导入耗时约 29 分钟，0 失败 |

地方法规（15,040 部 / 628,976 条 / 83.4M 字）**暂不导入**（2026-10-19 决定）：按当前速率约需 5 小时、
向量占约 2.6 GB，且其体量是国家法律的 24 倍，混在同一库里会稀释国家法律的检索精度。
数据已下载在 `backend/data/datasets/hf/地方法规.parquet`，需要时单独建库即可：
`uv run python scripts/import_hf_laws.py --category 地方法规 --kb "地方性法规"`。

### 7.3 为什么不用 IMA 知识库分享页

IMA（ima.qq.com）的分享页是 SPA，没有公开 API，本环境也无法跑浏览器自动化；且其内容只是转载
国家法律法规数据库的公开法律文本。上面这个 CC0 数据集数据结构更规范（带 `article_no_cn` /
`chapter` / `status`），与引用溯源机制直接对齐，因此选它。

## 8. 测试与质量

```bash
cd backend
uv run pytest -q          # 单元测试：解析 / 切块 / 分词 / 引用 / 相关性量纲 / 问答缓存 / 数据导入
uv run ruff check app tests scripts   # 静态检查
```

## 9. 问答缓存（Redis）

同一知识库 + 同一问题的重复提问直接复用答案，延迟从**几十秒降到毫秒级**（实测 22.0s → 9ms，提速约 500 倍）。

```bash
cd backend
uv run python scripts/e2e_cache.py    # 端到端自测：命中 / 一致性 / 失效 三连验证
```

| 配置 | 默认 | 说明 |
|---|---|---|
| `QA_CACHE_ENABLED` | `true` | 关掉后完全不走缓存 |
| `QA_CACHE_TTL_SECONDS` | `21600` | 缓存有效期 6 小时 |

**失效策略（知识库版本号 epoch）**：每个知识库在 Redis 里维护一个计数器，
任何知识变动（导入文档 / 编辑知识块 / 删除文档 / 重建索引）都会 `INCR +1`。
缓存键里带这个版本号，所以知识一变，旧键**自然失效**（等 TTL 回收），
不需要遍历删 key，也没有「删一半又写进来」的竞态。

**降级策略**：Redis 挂了/超时 → 当作没有缓存，正常走完整 RAG 链路。缓存是优化，不是依赖。

**缓存键包含**：知识库 + 版本号 + 归一化问题（去空白）+ 模型标识 + `top_n` + 相关度阈值。
换模型或换检索参数的同一问题不会串味。

## 10. RAG 质量评测（RAGAS）

用 RAGAS 方法论对检索与生成质量做量化评估，内置 12 题测试集（覆盖 12 部法律，标准答案取自语料原文）。

```bash
cd backend
uv run python scripts/evaluate_rag.py --kb "中国法律条文库"   # 步骤 1：生成（12 题约 2 分钟）
uv run python scripts/ragas_score.py                          # 步骤 2：打分（约 6 分钟）
```

产物：`data/eval/rag_outputs.jsonl`（原始问答与上下文）、`ragas_scores.json`（指标）、`ragas_detail.csv`（逐题明细）。

### 评测结果（2026-10-18，裁判模型 agnes-3.0-flash）

| 指标 | 得分 | 含义 |
|---|---|---|
| context_recall | 1.000 | 标准答案所需信息全部被检索到 |
| context_precision | 1.000 | 检索结果信噪比，几乎无噪声 |
| faithfulness | 0.930 | 答案忠于检索上下文（防编造） |
| answer_relevancy | 0.930 | 答案切题、不跑题（LLM 裁判近似口径） |

生成阶段 12/12 命中期望条文号。详细归因分析见 `法智云_RAGAS质量评测报告.md`。

**两个评测口径上的坑（都已在脚本里处理，跑评测前务必了解）**：

1. **系统免责声明必须剔除后再送评**。每条答案末尾固定追加「以上内容仅供参考，不构成法律意见。」，
   它是合规话术而非模型对法律问题的陈述，但 RAGAS 裁判会判成「无依据声明」，
   12 题全因此各扣 1 条（faithfulness 0.667 → 剔除后 0.930）。原始答案仍完整保留在 `rag_outputs.jsonl`。
2. **裁判调用失败不能计 0 分**。云端免费额度会限流（429）与超时，
   旧实现把失败当成 0 分计入均值，导致 answer_relevancy 被拉到 0.4；现已改为只对成功调用求均值。

**已知局限**：样本仅 12 题且存在选择偏差；裁判为 7B 级小模型、判定偏宽松；
未做人工标注交叉验证；answer_relevancy 是 LLM 打分近似，非 RAGAS 原版向量口径，不可与公开榜单直接对比。

## 11. 部署说明

- **数据库与中间件容器化，应用本地运行**：`docker-compose.yml` 只编排 MySQL / Redis / Qdrant / MinIO 四个容器；
  后端用 `uv run uvicorn` 起、前端用 `npm run dev` 起，不需要构建镜像。
- 数据全部落在命名卷里（`mysql_data` / `redis_data` / `qdrant_data` / `minio_data`），
  `docker compose down` 停容器不丢数据，`docker compose down -v` 才会连数据一起清掉，慎用。
- 前后端通过 `/api` 相对路径通信：开发时由 Vite 代理转发，不涉及跨域配置。
- Python 依赖由 **uv** 锁定（`pyproject.toml` + `uv.lock`），`uv sync` 一键还原环境。
- 换机器部署：装好 Docker Desktop + uv + Node，`cp .env.example .env` 改好配置，按第 3 节三步走即可。
- 生产环境请务必修改 `.env` 中的 `SECRET_KEY`、MySQL 与 MinIO 凭据，并关闭 `DEBUG`。

## 12. 可观测性与压测

### 12.1 指标端点

后端暴露 `/metrics`（Prometheus 文本格式），无需额外依赖即可抓取：

```bash
curl http://127.0.0.1:18000/metrics | grep '^fzy_'
```

| 指标 | 类型 | 含义 |
|---|---|---|
| `fzy_http_requests_total` | Counter | 按 method / route / status 计数 |
| `fzy_http_request_seconds` | Histogram | HTTP 层延迟 |
| `fzy_rag_stage_seconds` | Histogram | RAG 各阶段：`rewrite` / `retrieve` / `rerank` / `generate` / `total` |
| `fzy_rag_requests_total` | Counter | 结果分布：`answered` / `refused` / `error` / `cached` |
| `fzy_qa_cache_total` | Counter | 缓存 `hit` / `miss` |
| `fzy_retrieval_candidates` | Histogram | 召回数与通过阈值的条数 |
| `fzy_retrieval_intent_total` | Counter | 意图分布（statute / term / case / government / other） |
| `fzy_keyword_index_ready` | Gauge | 全文索引是否可用（0 表示正在降级） |

**标签基数是被控制的**：route 用路由模板（`/api/v1/documents/{id}`）而不是真实路径，
问题文本、doc_id 一律不进标签，否则 Prometheus 时序会被撑爆。

### 12.2 Prometheus + Grafana（可选）

```bash
docker compose -f docker-compose.monitoring.yml up -d
# Prometheus  http://localhost:9090
# Grafana     http://localhost:3000（admin / admin，看板「法智云 · RAG 运行看板」已自动装载）
```

前提是后端已在宿主机 18000 运行。Prometheus 通过 `host.docker.internal` 抓取；
Linux 下 compose 里已配 `extra_hosts: host-gateway`。

### 12.3 并发压测

```bash
cd backend

# HTTP 层吞吐（不烧 LLM 额度）
uv run python scripts/loadtest.py --target health -c 50 -n 2000

# 真实问答链路（会调用 LLM，需要先登录拿 token 与 session_id）
uv run python scripts/loadtest.py --target chat -c 5 -n 20 \
    --token <JWT> --session-id <ses_xxx>
```

本机实测（Windows / Ryzen / 单进程 / 线程池 200）：

| 场景 | 并发 | 请求 | QPS | P50 | P95 | P99 |
|---|---|---|---|---|---|---|
| `/healthz` | 50 | 2000 | 180 | 160 ms | 914 ms | 1737 ms |

> 真实瓶颈在 LLM 生成（单次回答 30~90 秒），HTTP 层的 QPS 只是排除框架开销的参考值。
> 压测脚本必须用 `Semaphore` 卡并发——第一版直接 `gather` 了 2000 个协程，
> 测出来的全是连接池排队时间（P50 飙到 117 秒），这个坑已修。

