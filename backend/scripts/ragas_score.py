#!/usr/bin/env python3
"""RAG 评估（RAGAS 方法论）：步骤 2，打分。

用法（Key 走环境变量，不落盘）：

    set AGNES_API_KEY=sk-xxx
    uv run python scripts/ragas_score.py

⚠️ ragas 在主依赖中且版本已锁定。**不要把 langchain 升到 1.x**：
community 0.4.x 删除了 `chat_models.vertexai` 模块，ragas 0.4.3 顶层 import 它，
升级会让本脚本在 `from ragas import evaluate` 处直接崩溃。

可选环境变量：
    AGNES_API_KEY   API Key（必填）
    JUDGE_BASE_URL  默认 https://apihub.agnes-ai.com/v1
    JUDGE_MODEL     默认 agnes-3.0-flash

指标含义：
    faithfulness      答案是否忠于检索到的上下文（有无编造）
    answer_relevancy  答案是否切题（有无跑题/冗余）
    context_precision 检索结果里相关内容是否排在前面（信噪比）
    context_recall    标准答案所需信息是否都被检索到（召回完整性）

⚠️ 注意：打分前会剔除系统在每条答案末尾**固定追加的免责声明**
（"以上内容仅供参考，不构成法律意见。"）。它是合规话术而非模型对法律问题的陈述，
但 RAGAS 裁判不知道这一点，会把它判成无依据声明，系统性拉低 faithfulness
（实测 12 题全因此各扣 1 条声明）。原始答案完整保留在 rag_outputs.jsonl，可复现未剔除的结果。

内置测试集覆盖 12 部不同法律，标准答案均取自语料原文。
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "data" / "eval" / "rag_outputs.jsonl"

# 系统在每条答案末尾固定追加的免责声明（见 llm_gateway.SYSTEM_PROMPT 规则 6）。
# 它是合规性固定话术、不是模型对法律问题的事实陈述，但 RAGAS 裁判不知道这一点，
# 会把它判成「无依据声明」，从而系统性拉低 faithfulness。
# 因此打分前剔除；原始答案仍完整保留在 rag_outputs.jsonl 中，可复现未剔除的结果。
_DISCLAIMER_RE = re.compile(
    r"(以上内容)?仅供参考[，,]?\s*不构成法律意见[。.]?|本回答仅供参考[，,]?\s*不构成法律意见[。.]?"
)


def strip_disclaimer(answer: str) -> str:
    return _DISCLAIMER_RE.sub("", answer or "").strip()


def main() -> None:
    if not DATA.exists():
        raise SystemExit(f"未找到评测数据：{DATA}\n请先执行 `uv run python scripts/evaluate_rag.py --kb <知识库>`")

    api_key = os.environ.get("AGNES_API_KEY", "").strip()
    if not api_key:
        raise SystemExit("请设置环境变量 AGNES_API_KEY")

    try:
        from datasets import Dataset
        from langchain_openai import ChatOpenAI
        from ragas import evaluate
        from ragas.llms import LangchainLLMWrapper
        from ragas.metrics import context_precision, context_recall, faithfulness
        from ragas.run_config import RunConfig
    except ImportError as exc:
        raise SystemExit(
            f"缺少评估依赖：{exc}\n"
            "ragas 在主依赖中（版本已锁定）。请执行：uv sync\n"
            "若刚升级过 langchain，请回退到 0.3 系列——1.x 会让 ragas 无法 import。"
        ) from exc

    rows = [json.loads(line) for line in DATA.read_text(encoding="utf-8").splitlines() if line.strip()]
    valid = [r for r in rows if r.get("answer") and r.get("answer").strip()]
    empty = len(rows) - len(valid)
    if empty:
        print(f"⚠️ 跳过 {empty} 条答案为空（生成阶段失败，不计入指标）")

    # 剔除系统免责声明后再送评（原始答案仍在 rag_outputs.jsonl，可复现未剔除结果）
    stripped = sum(1 for r in valid if strip_disclaimer(r["answer"]) != r["answer"].strip())
    for r in valid:
        r["answer"] = strip_disclaimer(r["answer"])
    if stripped:
        print(f"ℹ️ 已从 {stripped}/{len(valid)} 条答案中剔除系统免责声明（它是合规固定话术，非模型事实陈述）")

    dataset = Dataset.from_list(
        [
            {
                "question": r["question"],
                "answer": r["answer"],
                "contexts": r["contexts"],
                "ground_truth": r["ground_truth"],
            }
            for r in valid
        ]
    )

    base_url = os.environ.get("JUDGE_BASE_URL", "https://apihub.agnes-ai.com/v1")
    model = os.environ.get("JUDGE_MODEL", "agnes-3.0-flash")
    llm = LangchainLLMWrapper(
        langchain_llm=ChatOpenAI(
            base_url=base_url, api_key=api_key, model=model, temperature=0, timeout=180
        ),
        # 云端免费额度并发很敏感（并发 16 直接 429），改为串行 + 退避重试
        run_config=RunConfig(
            timeout=180, max_retries=5, max_wait=30, max_workers=1, log_tenacity=False
        ),
    )

    print(f"评测 {len(dataset)} 条 | 裁判模型 {model}（串行执行，避免限流）\n")
    # answer_relevancy 的原版实现依赖 embedding 相似度，而 Agnes 无 embedding 模型，
    # 因此该指标改用 LLM 裁判近似（口径不同，报告中单独标注）。
    result = evaluate(
        dataset,
        metrics=[faithfulness, context_precision, context_recall],
        llm=llm,
        raise_exceptions=False,
    )

    df = result.to_pandas()
    scores = {}
    for k, v in df.mean(numeric_only=True).items():
        if v == v and v is not None:  # 排除 NaN
            scores[k] = round(float(v), 4)
    rel = judge_relevance(valid, base_url, api_key, model)
    if rel:
        scores["answer_relevancy(llm近似)"] = rel

    print("=" * 62)
    print(f"{'指标':26s}{'得分':>8s}   说明")
    print("-" * 62)
    notes = {
        "faithfulness": "答案是否忠于上下文（防编造）",
        "answer_relevancy(llm近似)": "答案是否切题（LLM 裁判，非向量口径）",
        "context_precision": "相关内容是否排在前（信噪比）",
        "context_recall": "标准答案信息是否被召回",
    }
    for metric, score in scores.items():
        print(f"{metric:26s}{score:8.3f}   {notes.get(metric, '')}")
    print("=" * 62)
    if empty:
        print(f"注：另有 {empty} 条因答案为空未计入（生成失败，非检索问题）")

    out = DATA.parent / "ragas_scores.json"
    out.write_text(json.dumps(scores, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n已写出 {out}")

    # 逐条明细，便于定位是哪些题拖了后腿
    detail = DATA.parent / "ragas_detail.csv"
    df.to_csv(detail, index=False, encoding="utf-8-sig")
    print(f"已写出 {detail}")


def judge_relevance(rows: list[dict], base_url: str, api_key: str, model: str) -> float:
    """answer_relevancy 的 LLM 近似：判断答案是否切题、无冗余跑题。

    注意：RAGAS 原版用「由答案反推问题 → 与原问题的 embedding 相似度」，
    需要 embedding 模型；Agnes 不提供，故改用直接打分（口径不同，不可与官方基准直接对比）。
    """
    from langchain_openai import ChatOpenAI

    prompt = (
        "请判断下面的【答案】是否切题地回答了【问题】，"
        "既不能遗漏要点，也不能包含与问题无关的内容。\n"
        "只输出一个 0 到 1 之间的小数，不要输出任何其他文字。\n\n"
        "【问题】{q}\n【答案】{a}\n\n评分："
    )
    llm = ChatOpenAI(base_url=base_url, api_key=api_key, model=model, temperature=0, timeout=180)
    total, scored, failed = 0.0, 0, 0
    for r in rows:
        try:
            resp = llm.invoke(prompt.format(q=r["question"], a=r["answer"]))
            text = resp.content.strip()
            value = float("".join(ch for ch in text if ch.isdigit() or ch == "."))
            total += value
            scored += 1
        except Exception:  # noqa: BLE001
            # 失败不计入分母：否则一次超时/限流会被当成 0 分，把均值拉低
            failed += 1
            continue
    if failed:
        print(f"⚠️ answer_relevancy：{failed}/{len(rows)} 题裁判调用失败，未计入均值")
    return round(total / max(scored, 1), 4)


if __name__ == "__main__":
    sys.exit(main())
