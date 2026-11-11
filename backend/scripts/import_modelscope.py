#!/usr/bin/env python3
"""把 ModelScope 法律数据集导入法智云知识库（RAG 线）。

设计要点：生成的 Markdown 让**每一「条」单独起行且以「第X条」开头**，
这样结构化解析器能识别条款边界、切块器按条款聚合，命中我们
`chunker` / `retriever` 的 article_no 与 heading_path 链路。

用法（在 backend/ 目录下）：

    # 先看仓库里到底有什么文件（推荐第一步，避免瞎猜文件名）
    uv run python scripts/import_modelscope.py \
        --dataset Panda233/china_legal_articles_samples --list

    # 自动从 ModelScope 下载并导入
    uv run python scripts/import_modelscope.py \
        --dataset Panda233/china_legal_articles_samples \
        --file law_item.jsonl \
        --kb "中国法律条文库"

    # 数据集在 ModelScope 下架了，改从 HuggingFace 镜像拉
    uv run python scripts/import_modelscope.py \
        --source hf --dataset owner/legal-ft \
        --file data/train.jsonl --schema ft_qa --kb "法律问答库"

    # 用本地已下载的 jsonl（无需联网）
    uv run python scripts/import_modelscope.py \
        --local data/datasets/law_item.jsonl --schema law_article \
        --kb "中国法律条文库"

    # 只看转换结果不导入
    uv run python scripts/import_modelscope.py --local ... --kb X --dry-run

支持的数据 schema：
    law_article —— title / classification / num / contents（法条，按 title 分组）
    ft_qa       —— instruction / input / output（法律问答，微调用）

公开接口现状（2026-10-17 实测，勿改回旧写法）：
    · **文件下载**（匿名可用）：GET
      https://modelscope.cn/api/v1/datasets/{ns}/{name}/repo?Revision={rev}&FilePath={path}
      → 302 跳到 CDN，跟随重定向即可。
    · **列根目录**（匿名可用）：GET
      https://modelscope.cn/api/v1/datasets/{ns}/{name}/repo/tree?Revision={rev}&FilePath=/
    · ⚠️ 旧式「列根目录」/repo?FilePath=（空值）已失效，一律返回 404。
    · ⚠️ /repo/tree 的 FilePath 参数被忽略，**只能列根目录**，子目录文件必须知道确切路径。
    · HuggingFace 公开仓库：GET https://huggingface.co/datasets/{id}/resolve/{rev}/{path}；
      gated 仓库需设 HF_TOKEN（走 Authorization: Bearer）。
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402
from sqlalchemy import delete  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.core.db import SessionLocal  # noqa: E402
from app.models import Document, DocumentChunk, KnowledgeBase, User  # noqa: E402
from app.services.pipeline import process_document  # noqa: E402
from app.services.storage import storage  # noqa: E402
from app.utils import new_id  # noqa: E402
from app.utils.enums import DocumentStatus, SourceType  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
log = logging.getLogger("import")

MODELSCOPE_ENDPOINT = "https://modelscope.cn"
HF_ENDPOINT = "https://huggingface.co"
CACHE_DIR = Path(__file__).resolve().parents[1] / "data" / "datasets"


def _human(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024:
            return f"{n:.1f}{unit}"
        n /= 1024
    return f"{n:.1f}PB"


# ---------------------------------------------------------------- 列举
def parse_tree_files(data: dict) -> list[dict]:
    """解析 /repo/tree 响应（纯函数，便于单测）。

    返回 [{"path", "type", "size"}]，type ∈ {"blob", "tree"}。
    """
    out: list[dict] = []
    for f in data.get("Files") or []:
        path = f.get("Path") or f.get("Name") or ""
        if not path:
            continue
        out.append(
            {
                "path": path,
                "type": "tree" if f.get("Type") == "tree" else "blob",
                "size": int(f.get("Size") or 0),
            }
        )
    return out


def list_repo_files(dataset: str, revision: str = "master") -> list[dict]:
    """列举 ModelScope 数据集仓库**根目录**（匿名、免登录）。

    注意：/repo/tree 忽略子目录参数，只能看到根目录；
    子目录里的文件必须直接给出完整路径下载。
    """
    ns, name = dataset.split("/", 1)
    url = f"{MODELSCOPE_ENDPOINT}/api/v1/datasets/{ns}/{name}/repo/tree"
    with httpx.Client(timeout=60.0) as client:
        resp = client.get(url, params={"Revision": revision, "FilePath": "/"})
    if resp.status_code != 200:
        raise SystemExit(f"列举仓库失败：{dataset}（HTTP {resp.status_code}，可能不存在或需登录）")
    return parse_tree_files(resp.json().get("Data") or {})


def _hf_headers() -> dict:
    """gated 仓库需要 HF_TOKEN；公开仓库不带也能下。"""
    token = os.getenv("HF_TOKEN") or os.getenv("HUGGING_FACE_HUB_TOKEN")
    return {"Authorization": f"Bearer {token}"} if token else {}


# ---------------------------------------------------------------- 下载
def download_file(
    dataset: str,
    file_path: str,
    revision: str | None = None,
    source: str = "modelscope",
) -> Path:
    """匿名下载数据集文件（无需登录）。source ∈ {modelscope, hf}。"""
    ns, name = dataset.split("/", 1)
    # HF 默认分支是 main，ModelScope 是 master——别把 master 硬塞给 HF
    revision = revision or ("main" if source == "hf" else "master")
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    dest = CACHE_DIR / f"{ns}__{name}__{Path(file_path).name}"
    if dest.exists() and dest.stat().st_size > 0:
        log.info("命中本地缓存：%s（%s）", dest, _human(dest.stat().st_size))
        return dest

    if source == "hf":
        url = f"{HF_ENDPOINT}/datasets/{dataset}/resolve/{revision}/{file_path}"
        params, headers = None, _hf_headers()
    else:
        url = f"{MODELSCOPE_ENDPOINT}/api/v1/datasets/{ns}/{name}/repo"
        params, headers = {"Revision": revision, "FilePath": file_path}, {}

    log.info("下载 [%s] %s / %s …", source, dataset, file_path)
    total = 0
    with httpx.Client(timeout=900.0, follow_redirects=True) as client:
        with client.stream("GET", url, params=params, headers=headers) as resp:
            if resp.status_code == 404:
                _raise_not_found(dataset, file_path, revision, source)
            if resp.status_code in (401, 403):
                raise SystemExit(
                    f"无权限下载：{dataset}/{file_path}（HTTP {resp.status_code}）。"
                    "gated 仓库请设置环境变量 HF_TOKEN 后重试。"
                )
            resp.raise_for_status()
            with dest.open("wb") as fh:
                for chunk in resp.iter_bytes(chunk_size=1 << 20):
                    fh.write(chunk)
                    total += len(chunk)
                    if total % (64 << 20) < (1 << 20):
                        log.info("  已下载 %s …", _human(total))
    log.info("下载完成：%s（%s）", dest, _human(total))
    return dest


def _raise_not_found(dataset: str, file_path: str, revision: str, source: str) -> None:
    """404 时尽量告诉用户仓库里现在还有什么，别让ta瞎猜。"""
    if source == "hf":
        raise SystemExit(
            f"文件不存在：{dataset}@{revision}/{file_path}\n"
            f"可用浏览器确认：{HF_ENDPOINT}/datasets/{dataset}/tree/{revision}"
        )
    try:
        entries = list_repo_files(dataset, revision)
    except SystemExit:
        entries = []
    lines = [f"文件不存在：{dataset}@{revision}/{file_path}", "", "仓库根目录现有内容："]
    if entries:
        for e in entries:
            tag = "[目录]" if e["type"] == "tree" else "[文件]"
            lines.append(f"  {tag} {e['path']}  {_human(e['size'])}")
        lines.append("（子目录内容无法通过公开接口列举，需给出完整路径）")
    else:
        lines.append("  （无法列举，数据集可能已下架）")
    lines.append("")
    lines.append("提示：若数据集已从 ModelScope 下架，可尝试 --source hf 从 HuggingFace 镜像拉取。")
    raise SystemExit("\n".join(lines))


# ---------------------------------------------------------------- 转换
def read_jsonl(path: Path) -> list[dict]:
    rows: list[dict] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, list):
            rows.extend(obj)
        elif isinstance(obj, dict):
            rows.append(obj)
    return rows


def convert_law_articles(rows: list[dict]) -> list[tuple[str, str]]:
    """法条 schema → [(文件名, markdown)]，按 title（一部法律）聚合。

    数据坑（实测）：
      · 少数行把 `title` 写成 `text`；
      · `contents` 常已自带「第X条」前缀，直接拼会重复，需去重。
    """
    groups: dict[str, list[dict]] = {}
    classification: dict[str, str] = {}
    for row in rows:
        title = (row.get("title") or row.get("text") or "").strip()
        if not title:
            continue
        title = title.strip("《》")
        groups.setdefault(title, []).append(row)
        if not classification.get(title):
            cls = (row.get("classification") or "").strip()
            cls = cls.lstrip("类别").lstrip(":").lstrip("：").strip()
            classification[title] = cls

    docs: list[tuple[str, str]] = []
    for title, items in groups.items():
        # 出处信息并入 h1（作为 heading_path 的一部分），
        # 不要单独成段——否则会被当成一个 article_no=None 的噪声知识块进索引。
        head = f"# {title}"
        if classification.get(title):
            head += f" ｜ 类别：{classification[title]}"
        parts = [head, "", "## 条文", ""]
        for it in items:
            num = (it.get("num") or "").strip()
            content = (it.get("contents") or "").strip()
            if not content:
                continue
            if num and content.startswith(num):
                rest = content[len(num) :].lstrip()
                line = f"{num} {rest}" if rest else num  # contents 已自带条号，仅补空格
            elif num:
                line = f"{num} {content}"
            else:
                line = content
            parts.append(line)
            parts.append("")
        docs.append((title.replace("/", "_"), "\n".join(parts).strip() + "\n"))
    return docs


def convert_ft_qa(rows: list[dict]) -> list[tuple[str, str]]:
    """问答 schema → [(文件名, markdown)]，每 50 问一个文件。"""
    docs: list[tuple[str, str]] = []
    batch_size = 50
    for start in range(0, len(rows), batch_size):
        chunk = rows[start : start + batch_size]
        parts = ["# 法律问答数据集", "", "> 来源：ModelScope 法律问答数据集（Alpaca 格式）", ""]
        for i, row in enumerate(chunk, start=start + 1):
            parts += [f"## 问题 {i}", row.get("instruction", "").strip(), ""]
            if (row.get("input") or "").strip():
                parts += ["### 补充信息", row["input"].strip(), ""]
            parts += ["### 回答", row.get("output", "").strip(), ""]
        docs.append((f"法律问答_{start // batch_size + 1:03d}", "\n".join(parts).strip() + "\n"))
    return docs


CONVERTERS = {"law_article": convert_law_articles, "ft_qa": convert_ft_qa}


# ---------------------------------------------------------------- 入库
def ensure_kb(db, name: str, username: str) -> KnowledgeBase:
    owner = db.query(User).filter(User.username == username).first()
    if owner is None:
        raise SystemExit(f"用户不存在：{username}（请先启动一次后端创建初始管理员）")
    kb = db.query(KnowledgeBase).filter(KnowledgeBase.name == name).first()
    if kb:
        log.info("复用已有知识库：%s（%s）", kb.name, kb.id)
        return kb
    kb = KnowledgeBase(
        id=new_id("kb"),
        name=name,
        description="由 scripts/import_modelscope.py 自动导入",
        owner_id=owner.id,
        visibility="shared",
    )
    db.add(kb)
    db.commit()
    log.info("已创建知识库：%s（%s）", kb.name, kb.id)
    return kb


def import_docs(db, kb: KnowledgeBase, username: str, docs: list[tuple[str, str]], dry_run: bool, force: bool = False) -> None:
    started = time.perf_counter()
    ok = failed = skipped = 0

    for idx, (filename, markdown) in enumerate(docs, start=1):
        if dry_run:
            log.info("[dry-run] %d/%d %s（%d 字）", idx, len(docs), filename, len(markdown))
            ok += 1
            continue

        existing = (
            db.query(Document)
            .filter(Document.kb_id == kb.id, Document.title == filename)
            .first()
        )
        if existing and existing.status == DocumentStatus.INDEXED and not force:
            log.info("跳过已入库：%s", filename)
            skipped += 1
            continue

        if existing:
            # --force：先清理旧文档及其派生数据（知识块 + 向量），避免重复入库
            from app.services.vector_store import vector_store

            try:
                vector_store.delete_by_doc(existing.id)
            except Exception:  # noqa: BLE001
                pass
            db.execute(delete(DocumentChunk).where(DocumentChunk.doc_id == existing.id))
            db.delete(existing)
            db.commit()

        doc_id = new_id("doc")
        key = f"kb/{kb.id}/doc/{doc_id}.md"
        storage.put_bytes(key, markdown.encode("utf-8"), content_type="text/markdown")
        doc = Document(
            id=doc_id,
            kb_id=kb.id,
            source_type=SourceType.FILE,
            source_ref=key,
            title=filename,
            status=DocumentStatus.UPLOADED,
            created_by=username,
        )
        db.add(doc)
        db.commit()

        try:
            process_document(db, doc.id)
            db.refresh(doc)
            if doc.status == DocumentStatus.INDEXED:
                ok += 1
                log.info("✓ %d/%d %s → %d 块", idx, len(docs), filename, doc.chunk_count)
            else:
                failed += 1
                log.error("✗ %s → %s：%s", filename, doc.status, doc.error)
        except Exception as exc:  # noqa: BLE001
            failed += 1
            log.exception("✗ %s 处理异常：%s", filename, exc)

    log.info(
        "导入完成：成功 %d，失败 %d，跳过 %d，耗时 %.1fs%s",
        ok,
        failed,
        skipped,
        time.perf_counter() - started,
        "（dry-run）" if dry_run else "",
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="把 ModelScope 法律数据集导入法智云知识库")
    parser.add_argument("--dataset", help="ModelScope/HuggingFace 数据集 ID，如 Panda233/china_legal_articles_samples")
    parser.add_argument("--file", help="仓库内文件名（配合 --dataset，子目录需给完整路径）")
    parser.add_argument("--source", default="modelscope", choices=("modelscope", "hf"), help="下载源，默认 modelscope")
    parser.add_argument("--list", action="store_true", help="只列举 ModelScope 仓库根目录，不下载不导入")
    parser.add_argument("--local", help="本地 jsonl 路径（免下载）")
    parser.add_argument("--revision", default=None, help="分支/版本，默认：modelscope=master，hf=main")
    parser.add_argument("--schema", default="law_article", choices=sorted(CONVERTERS))
    parser.add_argument("--kb", help="目标知识库名称（不存在则创建）")
    parser.add_argument("--user", default=settings.admin_username)
    parser.add_argument("--limit", type=int, default=0, help="只导入前 N 个文档（调试用）")
    parser.add_argument("--force", action="store_true", help="强制重新处理已入库的文档")
    parser.add_argument("--dry-run", action="store_true", help="只转换不入库")
    args = parser.parse_args()

    if args.list:
        if args.source != "modelscope":
            parser.error("--list 仅支持 ModelScope 源")
        if not args.dataset:
            parser.error("--list 需要 --dataset")
        entries = list_repo_files(args.dataset, args.revision)
        log.info("%s@%s 根目录共 %d 项：", args.dataset, args.revision, len(entries))
        for e in entries:
            tag = "[目录]" if e["type"] == "tree" else "[文件]"
            log.info("  %s %-42s %10s", tag, e["path"], _human(e["size"]))
        log.info("（子目录内容无法通过公开接口列举，需给出完整路径；HuggingFace 源请去网页确认）")
        return

    if not args.kb:
        parser.error("需要 --kb 指定目标知识库（--list 模式除外）")

    if args.local:
        src = Path(args.local)
    else:
        if not args.dataset or not args.file:
            parser.error("需要同时提供 --dataset 与 --file，或改用 --local")
        src = download_file(args.dataset, args.file, args.revision, args.source)

    rows = read_jsonl(src)
    if not rows:
        raise SystemExit(f"未解析到任何数据：{src}")
    log.info("读取 %d 行原始数据", len(rows))

    docs = CONVERTERS[args.schema](rows)
    if args.limit:
        docs = docs[: args.limit]
    log.info("转换得到 %d 个文档（schema=%s）", len(docs), args.schema)
    if not docs:
        raise SystemExit("转换结果为空，请检查 --schema 是否匹配")

    db = SessionLocal()
    try:
        kb = ensure_kb(db, args.kb, args.user)
        import_docs(db, kb, args.user, docs, args.dry_run, args.force)
    finally:
        db.close()


if __name__ == "__main__":
    main()
