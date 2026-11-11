"""查询改写：把带指代的多轮追问补全成可独立检索的完整问题。

不这么做的话，第二轮问「那试用期呢」，检索会拿着这七个字去查，
向量和关键词都召回不到东西——因为真正的信息在上一轮的上下文里。

只在**确实需要**时改写（含指代 / 极短问句且有历史），
因为改写本身要一次 LLM 调用，无条件执行会给每个问题加 1~3 秒。
"""

from __future__ import annotations

import logging
import re

from langchain_core.messages import HumanMessage

logger = logging.getLogger("fazhiyun")

_PRONOUNS = ("它", "这个", "那个", "该", "上述", "前者", "后者", "这条", "那", "呢", "此")
_MAX_HISTORY_CHARS = 600

_PROMPT = """把下面这轮追问改写成**不依赖上下文、可以独立检索**的问题。

要求：
1. 补全被省略的主体（哪部法律、哪个事项），保留原问题的意图；
2. 只输出改写后的问题本身，不要解释、不要加引号、不要分点；
3. 如果原问题本身已经完整，原样输出。

最近对话：
{history}

追问：{question}

改写："""


def needs_rewrite(question: str, history: list[dict] | None) -> bool:
    """有历史 + （含指代词 或 极短问句）才需要改写。"""
    if not history:
        return False
    q = (question or "").strip()
    if not q:
        return False
    if any(p in q for p in _PRONOUNS):
        return True
    return len(q) <= 6


def _format_history(history: list[dict], limit: int = 4) -> str:
    lines: list[str] = []
    for msg in history[-limit:]:
        role = "用户" if msg.get("role") == "user" else "助手"
        content = (msg.get("content") or "").strip().replace("\n", " ")
        if content:
            lines.append(f"{role}：{content[:200]}")
    text = "\n".join(lines)
    return text[-_MAX_HISTORY_CHARS:]


def rewrite(client, question: str, history: list[dict]) -> str:
    """调用模型改写；任何异常都退回原问题（改写是优化，不是依赖）。"""
    prompt = _PROMPT.format(history=_format_history(history), question=question)
    try:
        raw = client.complete([HumanMessage(content=prompt)])
    except Exception as exc:  # noqa: BLE001
        logger.warning("查询改写失败，沿用原问题：%s", exc)
        return question

    text = (raw or "").strip()
    # 取第一行，去掉模型可能加的引号/前缀
    text = text.splitlines()[0].strip() if text else ""
    text = re.sub(r"^(改写|问题|答)[:：]\s*", "", text).strip().strip("“”\"'")
    if not text or len(text) > 200:
        return question
    return text
