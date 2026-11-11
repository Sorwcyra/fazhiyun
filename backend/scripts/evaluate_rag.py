#!/usr/bin/env python3
"""RAG 质量评估（RAGAS 方法论）：先生成阶段结果，再用 RAGAS 打分。

分两步是为了把「生成」与「打分」解耦：生成要跑真实检索链路，打分用 ragas
（它拖入 datasets / pandas / pyarrow 等重依赖，但仍在主依赖中，保证开箱可跑）。

    步骤 1（产出评测数据）
        uv run python scripts/evaluate_rag.py --kb "中国法律条文库"

    步骤 2（产出指标）
        set AGNES_API_KEY=sk-xxx
        uv run python scripts/ragas_score.py

⚠️ 两个脚本都依赖 **langchain 0.3 系列**。不要把 langchain 升到 1.x：
community 0.4.x 删除了 `chat_models.vertexai`，ragas 0.4.3 顶层 import 它，
升级会让 `from ragas import evaluate` 直接崩溃，整条评估链路失效。

指标含义：
    faithfulness      答案是否忠于检索到的上下文（有无编造）
    answer_relevancy  答案是否切题（有无跑题/冗余）
    context_precision 检索结果里相关内容是否排在前面（信噪比）
    context_recall    标准答案所需信息是否都被检索到（召回完整性）

内置测试集覆盖 12 部不同法律，标准答案均取自语料原文。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.db import SessionLocal  # noqa: E402
from app.models import KnowledgeBase  # noqa: E402
from app.services.rag import rag_service  # noqa: E402

# ---------------------------------------------------------------- 测试集
# (问题, 标准答案, 期望命中的「法律名·条号」)
TEST_SET: list[tuple[str, str, str]] = [
    (
        "申请商标注册可以自行办理吗？",
        "申请商标注册或者办理其他商标事宜，可以自行办理，也可以委托依法设立的商标代理机构办理。"
        "外国人或者外国企业在中国申请商标注册和办理其他商标事宜的，应当委托依法设立的商标代理机构办理。",
        "商标法·第十八条",
    ),
    (
        "必须使用注册商标的商品，未经核准注册可以销售吗？",
        "法律、行政法规规定必须使用注册商标的商品，必须申请商标注册，未经核准注册的，不得在市场销售。",
        "商标法·第六条",
    ),
    (
        "普通合伙人转变为有限合伙人后，对其原合伙企业债务承担什么责任？",
        "普通合伙人转变为有限合伙人的，对其作为普通合伙人期间合伙企业发生的债务承担无限连带责任。",
        "合伙企业法·第八十四条",
    ),
    (
        "社会保险经办机构负责哪些工作？",
        "社会保险经办机构提供社会保险服务，负责社会保险登记、个人权益记录、社会保险待遇支付等工作。",
        "社会保险法·第八条",
    ),
    (
        "遇到自然灾害需要临时调剂使用草原，应该怎么处理？",
        "遇到自然灾害等特殊情况，需要临时调剂使用草原的，按照自愿互利的原则，由双方协商解决；"
        "需要跨县临时调剂使用草原的，由有关县级人民政府或者共同的上级人民政府组织协商解决。",
        "草原法·第三十七条",
    ),
    (
        "公路养护资金是通过什么办法筹集的？",
        "国家采用依法征税的办法筹集公路养护资金。依法征税筹集的公路养护资金，必须专项用于公路的养护和改建。",
        "公路法·第三十六条",
    ),
    (
        "谁牵头负责反电信网络诈骗工作？",
        "公安机关牵头负责反电信网络诈骗工作，金融、电信、网信、市场监管等有关部门依照职责履行监管主体责任。",
        "反电信网络诈骗法·第六条",
    ),
    (
        "国家鼓励为残疾人、老年人提供哪些无障碍服务？",
        "国家鼓励邮政、快递企业为行动不便的残疾人、老年人提供上门收寄服务，"
        "并鼓励各类服务场所为残疾人、老年人提供辅助器具、咨询引导等无障碍服务。",
        "无障碍环境建设法·第四十五条",
    ),
    (
        "在乡、村庄规划区内未依法取得乡村建设规划许可证进行建设，会怎么处理？",
        "由乡、镇人民政府责令停止建设、限期改正；逾期不改正的，可以拆除。",
        "城乡规划法·第六十五条",
    ),
    (
        "父母或者其他监护人应当为未成年人履行哪些监护职责？",
        "父母或其他监护人应当为未成年人提供生活、健康、安全等方面的保障，关注未成年人的生理、心理状况。",
        "未成年人保护法·第十六条",
    ),
    (
        "国家如何保障长江流域生态环境保护和修复的资金？",
        "国务院和长江流域县级以上地方人民政府应当加大长江流域生态环境保护和修复的财政投入，"
        "并专项安排长江流域生态环境保护资金。",
        "长江保护法·第七十五条",
    ),
    (
        "非法印制烟草制品商标标识的，会受到什么处罚？",
        "由工商行政管理部门销毁印制的商标标识，没收违法所得，并处罚款。",
        "烟草专卖法·第三十四条",
    ),
]

OUT_PATH = Path(__file__).resolve().parents[1] / "data" / "eval" / "rag_outputs.jsonl"


def run(kb_id: str, limit: int) -> None:
    db = SessionLocal()
    try:
        rows = []
        for idx, (question, ground_truth, expect) in enumerate(TEST_SET[:limit] or TEST_SET, start=1):
            answer, contexts = "", []
            for event in rag_service.answer_stream(
                db, question=question, kb_id=kb_id, top_n=5, score_threshold=0.15
            ):
                if event["event"] == "message":
                    answer += event["data"].get("delta", "")
                elif event["event"] == "retrieval":
                    contexts = [it["content"] for it in event["data"].get("items", [])]
            rows.append(
                {
                    "question": question,
                    "answer": answer.strip(),
                    "contexts": contexts,
                    "ground_truth": ground_truth,
                    "expect": expect,
                    "retrieved": len(contexts),
                }
            )
            hit = "✓" if any(expect.split("·")[1] in c[:20] for c in contexts) else "✗"
            print(f"[{idx:2d}/{len(rows)}] {hit} 期望 {expect} | 召回 {len(contexts)} 块 | 答 {len(answer)} 字")

        OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
        with OUT_PATH.open("w", encoding="utf-8") as fh:
            for r in rows:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")
        print(f"\n已写出 {OUT_PATH}（{len(rows)} 条）")
        print("下一步：在 ragas 环境执行 `uv run python scripts/ragas_score.py`")
    finally:
        db.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="RAG 评估：生成阶段结果")
    parser.add_argument("--kb", required=True, help="知识库名称")
    parser.add_argument("--limit", type=int, default=0, help="只跑前 N 题（调试用）")
    args = parser.parse_args()

    db = SessionLocal()
    try:
        kb = db.query(KnowledgeBase).filter(KnowledgeBase.name == args.kb).first()
        if kb is None:
            raise SystemExit(f"知识库不存在：{args.kb}")
        kb_id = kb.id
    finally:
        db.close()

    run(kb_id, args.limit)


if __name__ == "__main__":
    main()
