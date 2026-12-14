# 法律法规语料快照

来源为 [senrylee/china-effective-laws-regulations](https://huggingface.co/datasets/senrylee/china-effective-laws-regulations/tree/11be732f1a529a46e02e8c1530bae3b84f967bc3/data/articles)，上游旧账号 senry5433 已重定向。版本 11be732f1a529a46e02e8c1530bae3b84f967bc3，2026-08-26，数据集标注 [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/)。本目录中的 Parquet 数据沿用上游许可。

| 类别 | 原始记录数 |
|---|---:|
| 法律 | 37,250 |
| 行政法规 | 23,309 |
| 司法解释 | 9,071 |
| 监察法规 | 347 |
| 地方法规 | 633,295 |
| 合计 | 703,272 |

每一类均保留原始字节。地方法规按每段 12,000,000 字节切分，最后一段较小。按 manifest.json 的 parts 顺序连接后，校验 SHA-256 再用 PyArrow 打开。其余四个文件可直接读取。以下命令在项目根目录运行，校验时不需要数据库或网络。

```powershell
python corpus/verify.py
```

原始记录包含不同修订版、相同条号及来源标记为尚未生效的条文。记录数不能当作独立有效条数。数据集覆盖范围和时效有限，核实正式文本请查阅[国家法律法规数据库](https://flk.npc.gov.cn/)及相应发布机关公告。
