# Windows 与 CentOS 双机部署

Windows 运行前后端。CentOS 运行 MySQL、Redis、Qdrant、MinIO、OpenViking、记忆向量服务及可选自训模型。仅在受信私网运行，限制服务端口的入站访问。跨主机传输密钥时应配置 TLS 或私有隧道。切勿公开数据库、模型端口或在演示中展示环境文件。

## 已有虚拟机

进入 /opt/fazhiyun。原始 docker-compose.yml 只有四个基础服务。deploy/centos/compose.yaml 补充 BGE 和自训模型，deploy/centos/memory.yaml 单独补充 OpenViking。该兼容文件使用预先载入的 fzy-openviking:0.5.8 镜像，私有的 .memory.env 提供 OPENVIKING_CONF_CONTENT，包含 trusted 模式密钥。不要提交该文件。若只需启动已创建的容器可直接使用 docker start，保留现有配置和卷。

```bash
cd /opt/fazhiyun
bash deploy/centos/show-demo.sh
docker compose -p fzy -f docker-compose.yml -f deploy/centos/compose.yaml -f deploy/centos/memory.yaml --profile law-model ps
```

## 新检出仓库

新版本根配置已经包含 OpenViking，无需叠加旧版 memory.yaml。在仓库根目录准备独立的 .env，按 .env.example 设置数据库和对象存储凭证、宿主机端口以及下列变量。不要把 Windows 上的所有密钥复制到虚拟机。

- FZY_BIND_IP 和 OPENVIKING_BIND_IP 均填虚拟机私网地址。
- OPENVIKING_API_KEY 填随机生成的 64 位十六进制密钥，后端与虚拟机保持一致。
- 若启用模型推理，设置 OPENVIKING_VLM_URL、OPENVIKING_VLM_MODEL 和 OPENVIKING_VLM_KEY。当前个人记忆采用文件读写，语义匹配由独立 BGE 服务完成。
- 先确认数据库端口、数据卷和防火墙规则。下列命令只适用于新部署，不用于覆盖既有虚拟机。

```bash
docker compose -f docker-compose.yml -f deploy/centos/compose.yaml --profile memory config --quiet
docker compose -f docker-compose.yml -f deploy/centos/compose.yaml --profile memory up -d
```

自训模型可选。准备 compose.yaml 引用的 GGUF 分片与 LoRA 文件后，追加 --profile law-model 再启动 law-model。权重不随代码仓库分发。

Windows 根目录 .env 将 DATABASE_URL、REDIS_URL、QDRANT_URL 和 MINIO_ENDPOINT 指向虚拟机对应服务。OPENVIKING_URL 填 http://虚拟机地址:1933，MEMORY_EMBEDDING_URL 填 http://虚拟机地址:18080/v1，MEMORY_EMBEDDING_MODEL 填 BAAI/bge-small-zh-v1.5。法条向量库的模型和向量维度必须与导入时一致，不要把 512 维记忆模型直接替换到 1024 维法条集合。

启动 Windows 后端后，在 backend 目录运行 python -m scripts.demo_memory 验证连接。详见[现场演示与调试](../../法智云现场演示与调试.md)。
