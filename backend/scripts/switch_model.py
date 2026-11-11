#!/usr/bin/env python3
"""切换默认生成模型：一条命令完成「启用 + 设为默认 + 清掉其他默认 + 冒烟验证」。

为什么要有这个脚本：模型配置存在 MySQL 里，而 `resolve_client` 只认
`status=active AND is_default=1`，历史上多次因为只改了 is_default 没改 status
（或反之）导致切换"成功"了但实际用的还是老模型（2026-10-18 踩过）。
这个脚本把两步锁在一起，并加一次真实生成冒烟，避免推理型模型空答案这类静默故障。

用法：
    uv run python scripts/switch_model.py --model deepseek      # 按模型名/名称模糊匹配
    uv run python scripts/switch_model.py --list                # 只看有哪些模型
    uv run python scripts/switch_model.py --model agnes --no-smoke   # 跳过冒烟验证

可选：--kb 指定冒烟测试用的知识库名（默认自动挑一个最大的知识库）。
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select  # noqa: E402

from app.core.db import SessionLocal  # noqa: E402
from app.models import Document, KnowledgeBase, ModelConfig  # noqa: E402
from app.services.llm_gateway import resolve_client  # noqa: E402


def list_models(db) -> None:
    rows = db.scalars(select(ModelConfig)).all()
    print(f"{'ID':28}{'名称':24}{'模型':34}{'状态':9}默认")
    print("-" * 110)
    for c in rows:
        mark = "★" if c.is_default else ""
        print(f"{c.id:28}{c.name[:22]:24}{c.model_name[:32]:34}{c.status:9}{mark}")


def pick(db, keyword: str) -> ModelConfig | None:
    kw = keyword.lower()
    rows = db.scalars(select(ModelConfig)).all()
    exact = [c for c in rows if c.model_name.lower() == kw or c.name.lower() == kw]
    if exact:
        return exact[0]
    fuzzy = [c for c in rows if kw in c.model_name.lower() or kw in c.name.lower() or kw in c.id.lower()]
    if len(fuzzy) == 1:
        return fuzzy[0]
    if not fuzzy:
        print(f"❌ 没有匹配「{keyword}」的模型配置")
        return None
    print(f"❌ 「{keyword}」匹配到多个，请用更精确的关键词：")
    for c in fuzzy:
        print(f"    {c.id}  {c.name}（{c.model_name}）")
    return None


def smoke(db, kb_name: str | None) -> bool:
    """用真实问题打一次，确认能产出非空答案（推理型模型空答案的防线）。"""
    from app.services.rag import rag_service

    kb = None
    if kb_name:
        kb = db.scalars(select(KnowledgeBase).where(KnowledgeBase.name == kb_name)).first()
        if kb is None:
            print(f"⚠️ 知识库「{kb_name}」不存在，冒烟测试将只看模型能否出字")
    if kb is None:
        # 挑一个文档最多的知识库（知识库本身不存块数，块数在 Document.chunk_count 上）
        from sqlalchemy import func

        kbs = db.scalars(select(KnowledgeBase)).all()
        if not kbs:
            print("⚠️ 没有任何知识库，冒烟测试将只看模型能否出字")
        else:
            totals = dict(
                db.execute(
                    select(Document.kb_id, func.sum(Document.chunk_count)).group_by(Document.kb_id)
                ).all()
            )
            kb = max(kbs, key=lambda k: totals.get(k.id) or 0)
            print(f"（自动选择知识库：{kb.name}，共 {totals.get(kb.id) or 0} 个知识块）")

    # 必须用能命中知识库的真实法律问题，否则系统会正确拒答、根本走不到生成路径
    question = "长江保护法第七十五条对资金保障是怎么规定的？"
    answer = ""
    refused = False
    t0 = time.perf_counter()
    try:
        for ev in rag_service.answer_stream(db, question=question, kb_id=kb.id if kb else "kb_missing"):
            if ev["event"] == "message":
                answer += ev["data"].get("delta", "")
            elif ev["event"] == "done":
                refused = ev["data"].get("refused", False)
    except Exception as exc:  # noqa: BLE001
        print(f"❌ 冒烟测试失败：{type(exc).__name__}: {str(exc)[:160]}")
        return False
    dt = time.perf_counter() - t0
    if not answer.strip():
        print("❌ 冒烟测试：模型返回了空答案（疑似推理型模型把 token 全烧在思考上）")
        return False
    if refused:
        print(f"⚠️ 冒烟测试：检索拒答（{dt:.1f}s），生成路径未被验证，请换 --kb 或换问题")
        return False
    _, tag = resolve_client(db, None)
    print(f"✅ 冒烟测试通过：{dt:.1f}s 出 {len(answer)} 字，当前默认 = {tag}")
    print(f"   答案开头：{answer.strip()[:60]}")
    return True


def main() -> int:
    ap = argparse.ArgumentParser(description="切换默认生成模型")
    ap.add_argument("--model", help="按模型名 / 配置名 / ID 模糊匹配")
    ap.add_argument("--list", action="store_true", help="列出现有模型配置")
    ap.add_argument("--no-smoke", action="store_true", help="跳过真实生成冒烟测试")
    ap.add_argument("--kb", help="冒烟测试用的知识库名称")
    args = ap.parse_args()

    db = SessionLocal()
    try:
        if args.list or not args.model:
            list_models(db)
            if not args.model:
                return 0

        cfg = pick(db, args.model)
        if cfg is None:
            return 1

        # 关键：status 与 is_default 必须同时改，否则 resolve_client 不认
        for c in db.scalars(select(ModelConfig)).all():
            c.is_default = False
        cfg.is_default = True
        cfg.status = "active"
        db.commit()
        print(f"已切换默认模型：{cfg.name}（{cfg.model_name} @ {cfg.base_url}）")

        _, tag = resolve_client(db, None)
        print(f"resolve_client 确认：{tag}")
        if tag != f"{cfg.provider}:{cfg.model_name}":
            print("⚠️ resolve_client 选中的模型与目标不一致，请检查其他配置")
            return 1

        if args.no_smoke:
            return 0
        print("\n--- 冒烟测试（真实生成一次）---")
        return 0 if smoke(db, args.kb) else 1
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
