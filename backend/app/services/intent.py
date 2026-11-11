"""意图分流：按问题类型调整检索参数与作答提示。

对应 SRS 的四类场景（法规条文 / 法律术语 / 案例评析 / 政务咨询）。
用**规则**而不是 LLM 分类，理由：分类任务简单、规则足够准，而多一次 LLM 调用
会给每个问题凭空加 1~3 秒延迟，还会引入新的失败点。规则错了也能靠重排兜住。

分流的实际作用不是「换一套系统」，而是：
- 案例类放宽阈值、多取几条（案例往往需要多个条文支撑）
- 术语类收紧阈值、少取几条（定义类问题候选过多反而稀释）
- 每类给不同的作答结构提示，让答案形态匹配问题类型
"""

from __future__ import annotations

import re

STATUTE = "statute"
TERM = "term"
CASE = "case"
GOVERNMENT = "government"
OTHER = "other"

_ARTICLE_RE = re.compile(r"第\s*[一二三四五六七八九十百千零〇\d]+\s*条")

# 顺序即优先级：先判案例（"法院判决依据哪条"应归案例而非法条）
_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    (CASE, ("案例", "判决", "判例", "裁定", "法院认为", "评析", "诉讼中", "二审", "一审")),
    (TERM, ("是什么意思", "什么是", "定义", "含义", "区别", "差异", "概念", "怎么理解")),
    (GOVERNMENT, ("办理", "申请", "流程", "材料", "窗口", "提交", "审批", "手续", "去哪里", "多久办")),
    (STATUTE, ("规定", "是否", "可以吗", "合法", "违法", "责任", "处罚", "应当", "不得", "有权")),
)

# 意图 → (top_n, 相关度阈值)
INTENT_PARAMS: dict[str, tuple[int, float]] = {
    STATUTE: (8, 0.15),
    TERM: (6, 0.18),
    CASE: (10, 0.12),
    GOVERNMENT: (8, 0.15),
    OTHER: (8, 0.15),
}

INTENT_HINTS: dict[str, str] = {
    STATUTE: "本题属于法条适用问题：直接给出条文依据，逐条标注（《法律全称》第X条），不要展开无关背景。",
    TERM: "本题属于法律术语解释：先给简明定义，再说明易混淆概念的差异，条文作为依据而非主体。",
    CASE: "本题涉及案例评析：区分事实认定与法律适用，引用相关条文；不对具体个案下倾向性结论。",
    GOVERNMENT: "本题属于政务咨询：按「办理条件 → 所需材料 → 办理流程」组织答案，并注明依据条文。",
    OTHER: "请依据参考资料直接作答，结论先行。",
}


def classify(question: str) -> str:
    """规则分类，返回意图标识。"""
    q = question or ""
    if _ARTICLE_RE.search(q):
        return STATUTE
    for intent, keywords in _RULES:
        if any(k in q for k in keywords):
            return intent
    return OTHER


def params_for(intent: str) -> tuple[int, float]:
    return INTENT_PARAMS.get(intent, INTENT_PARAMS[OTHER])


def hint_for(intent: str) -> str:
    return INTENT_HINTS.get(intent, INTENT_HINTS[OTHER])
