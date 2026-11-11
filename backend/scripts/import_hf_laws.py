#!/usr/bin/env python3
"""把 HuggingFace「全国现行法律法规合集」导入法智云知识库。

数据源：senry5433/china-effective-laws-regulations（CC0 公共领域）
        data/{articles,documents}/{法律,行政法规,司法解释,监察法规,地方法规}.parquet

用法：
    uv run python scripts/import_hf_laws.py --category 法律 --limit 20   # 先小批验证
    uv run python scripts/import_hf_laws.py --category 法律              # 全量（后台跑）
    uv run python scripts/import_hf_laws.py --category 行政法规
    uv run python scripts/import_hf_laws.py --list                       # 看各类规模

字段映射（parquet 一行 = 一部法律的一条条文 = 一个知识块）：
    title         → 文档标题（一部法律一个 Document）
    category      → 库内「类别」标注（现行有效）
    chapter       → 暂不入 heading_path（避免产生 article_no=None 的噪声块）
    article_no_cn → 条号（第一条/第二条…），引用溯源按它映射
    text          → 知识块正文
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import settings  # noqa: E402
from scripts.import_modelscope import ensure_kb, import_docs  # noqa: E402

log = logging.getLogger("fazhiyun")

LOCAL_DIR = Path(__file__).resolve().parents[1] / "data" / "datasets" / "hf"
HF_DATASET = "senry5433/china-effective-laws-regulations"
HF_REVISION = "main"
CATEGORIES = ["法律", "行政法规", "司法解释", "监察法规", "地方法规"]


def _parquet_path(category: str) -> Path:
    return LOCAL_DIR / f"{category}.parquet"


def ensure_local(category: str) -> Path:
    """本地没有就自动下载（articles 版，按条文切分）。"""
    path = _parquet_path(category)
    if path.exists():
        return path
    import httpx

    LOCAL_DIR.mkdir(parents=True, exist_ok=True)
    url = f"https://huggingface.co/datasets/{HF_DATASET}/resolve/{HF_REVISION}/data/articles/{category}.parquet"
    log.info("本地无 %s，开始下载：%s", path.name, url)
    with httpx.Client(timeout=600.0, follow_redirects=True) as client:
        with client.stream("GET", url) as resp:
            resp.raise_for_status()
            with path.open("wb") as fh:
                for chunk in resp.iter_bytes(chunk_size=1 << 20):
                    fh.write(chunk)
    log.info("下载完成：%s（%.1f MB）", path, path.stat().st_size / 1024 / 1024)
    return path


def convert(category: str) -> list[tuple[str, str]]:
    """parquet → [(文件名, markdown)]，一部法律一个文档。

    数据坑（实测，法律类 37250 行里约 30% 受影响）：
      该数据集把同一部法律的**多个修订版拼在了一起**——同一 (title, 条号) 会出现多行，
      其中 4862 行是完全重复、6432 行是不同修订版的冲突文本（如专利法第七十一条
      2008 版讲"泄露国家秘密"、2020 版讲"侵权赔偿"）。
      `filename_date` 可以区分修订版，因此按「最新修订版获胜」去重：
      同一条号只保留 filename_date 最大的那一行——这才是"现行有效"的含义。
    """
    import pandas as pd

    df = pd.read_parquet(_parquet_path(category))
    before = len(df)
    df = (
        df.sort_values("filename_date", kind="stable")
        .drop_duplicates(subset=["title", "article_no_cn"], keep="last")
    )
    logging.getLogger("fazhiyun").info(
        "%s：%d 行 → 去重后 %d 条（剔除多修订版重复 %d 条）",
        category, before, len(df), before - len(df),
    )
    rows = df.to_dict("records")

    groups: dict[str, list[dict]] = {}
    for row in rows:
        title = (row.get("title") or "").strip().strip("《》")
        text = (row.get("text") or "").strip()
        num = (row.get("article_no_cn") or "").strip()
        if not title or not text:
            continue
        groups.setdefault(title, []).append({"num": num, "text": text})

    docs: list[tuple[str, str]] = []
    for title, items in groups.items():
        head = f"# {title} ｜ 类别：{category}（现行有效）"
        parts = [head, "", "## 条文", ""]
        for it in items:
            num, text = it["num"], it["text"]
            if num and text.startswith(num):
                # text 已自带条号前缀，去掉重复部分
                text = text[len(num) :].lstrip()
                parts.append(f"{num} {text}".strip())
            elif num:
                parts.append(f"{num} {text}")
            else:
                parts.append(text)
            parts.append("")
        docs.append((title.replace("/", "_"), "\n".join(parts).strip() + "\n"))
    return docs


def main() -> None:
    parser = argparse.ArgumentParser(description="导入 HF 全国现行法律法规合集")
    parser.add_argument("--category", choices=CATEGORIES, help="要导入的类别")
    parser.add_argument("--list", action="store_true", help="只统计本地各类规模，不导入")
    parser.add_argument("--limit", type=int, default=0, help="只导入前 N 部法律（调试用）")
    parser.add_argument("--kb", default="全国现行有效法律", help="目标知识库名称（不存在则创建）")
    parser.add_argument("--user", default=settings.admin_username)
    parser.add_argument("--force", action="store_true", help="已入库的重新导入")
    parser.add_argument("--dry-run", action="store_true", help="只转换不入库")
    args = parser.parse_args()

    if args.list:
        import pandas as pd

        print(f"{'类别':10}{'条文数':>9}{'法律数':>8}{'字数':>11}  本地文件")
        for cat in CATEGORIES:
            p = _parquet_path(cat)
            if not p.exists():
                print(f"{cat:10}{'—':>9}{'—':>8}{'—':>11}  （未下载）")
                continue
            df = pd.read_parquet(p)
            print(f"{cat:10}{len(df):9}{df['title'].nunique():8}{int(df['n_chars'].sum()):11}  ✓ {p.name}")
        return

    if not args.category:
        parser.error("需要 --category（或 --list 查看本地数据）")

    t0 = time.perf_counter()
    docs = convert(args.category)
    if args.limit:
        docs = docs[: args.limit]
    log.info("%s：%d 部法律，合计 %d 字", args.category, len(docs), sum(len(d[1]) for d in docs))

    from app.core.db import SessionLocal

    db = SessionLocal()
    try:
        kb = ensure_kb(db, args.kb, args.user)
        import_docs(db, kb, args.user, docs, dry_run=args.dry_run, force=args.force)
    finally:
        db.close()
    log.info("总耗时 %.1fs", time.perf_counter() - t0)


if __name__ == "__main__":
    main()
