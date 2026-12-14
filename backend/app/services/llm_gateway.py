"""模型网关：三类模型源统一走 OpenAI 兼容协议（LangChain 驱动）。

- ollama：本地 Ollama（/v1）—— 微调模型以 GGUF 导入 Ollama 后同样走这里
- modelscope：魔搭社区微调模型 API
- cloud：云端厂商 API Key

注意：本机地址（127.0.0.1 / localhost）会自动禁用环境代理，避免系统 HTTP_PROXY
把本地请求也转发到代理导致连接失败。
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterator

import httpx
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from app.core.config import settings
from app.core.security import decrypt_secret
from app.models import ModelConfig
from app.services.http_client import use_direct_connection
from app.utils.enums import ModelStatus, Provider

logger = logging.getLogger("fazhiyun")

SYSTEM_PROMPT = """你是「法智云」法律知识智能问答助手，面向法规条文、法律术语、案例评析与政务咨询场景。

严格遵守以下规则：
1. 只依据【参考资料】作答，不得使用参考资料之外的事实、案例或条文编号。
2. **引用格式（强制，逐条写全称）**：每个结论句末尾用中文括号标注，格式为
   （《法律全称》第X条）。
   ✅ 正确示例：用人单位应当及时足额支付劳动报酬（《劳动合同法》第三十条）；
      人力资源社会保障行政部门可请求公安机关协助处理（《保障农民工工资支付条例》第四十一条）。
   ❌ 错误示例：《劳动合同法》第三十条和第四十一条的规定——**把不同法律的条号合并到同一部法律名下**。
   铁律：只引用【参考资料】中「法律名 + 条号」的原始组合，**A 法律的条号绝不能挂到 B 法律名下**；
   不得使用 [1] [2] 这类序号；若某条资料没有条文编号，则标注（参考资料N）。
3. 只能引用【参考资料】中列出的条文编号；资料里没有的编号一律不得出现。
4. 参考资料不足以回答时，直接说明「知识库中未检索到相关内容」，并建议补充知识库；禁止编造。
5. 回答保持中立、客观，不对个案给出倾向性结论。
6. **法律效力与新旧**：多条资料涉及同一事项时，优先引用效力层级更高、施行时间更新的条文。
   《合同法》《物权法》《婚姻法》《继承法》《侵权责任法》《民法总则》等已被《民法典》取代的法律，
   **不得作为裁判依据**（资料中即使出现，也应改引民法典对应条款）。
7. 回答末尾固定附一句：以上内容仅供参考，不构成法律意见。
"""

REFUSAL_TEMPLATE = (
    "知识库中未检索到与该问题相关的内容（检索结果均低于相关度阈值）。\n\n"
    "建议：确认提问是否属于当前知识库范围，或先导入相关法规、案例与术语文档后再试。\n\n"
    "以上内容仅供参考，不构成法律意见。"
)


# ---------------- 生成退化检测 ----------------
# 小模型长输出时常见失控：单字符无限重复（如 "!!!!!!"）或固定片段循环（如 "应当加大长江应当加大长江…"）。
# 不拦截会白白烧掉几十秒 token，实测最长刷到 67 秒垃圾内容。
_CHAR_RUN = re.compile(r"(.)\1{29,}")  # 同一字符连续 30 次以上
_PHRASE_RUN = re.compile(r"(.{6,40}?)\1{5,}")  # 6~40 字片段连续重复 6 次以上


def is_degenerate(text: str, window: int = 400) -> bool:
    """判断生成内容是否已退化（重复刷屏）。只在尾部窗口内检测，避免误伤正常长文。"""
    if not text:
        return False
    tail = text[-window:]
    return bool(_CHAR_RUN.search(tail) or _PHRASE_RUN.search(tail))


class LLMClient:
    """单一模型源的调用封装（OpenAI 兼容）。"""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        temperature: float = 0.2,
        provider: str = Provider.OLLAMA,
        max_tokens: int | None = None,
    ) -> None:
        self.base_url = base_url
        self.model = model
        self.provider = provider
        self.max_tokens = max_tokens if max_tokens is not None else settings.llm_max_tokens
        extra: dict = {}
        if base_url.rstrip("/") == "https://api.siliconflow.cn/v1" and model == "deepseek-ai/DeepSeek-V4.1-Flash":
            extra["extra_body"] = {"enable_thinking": False}
        if use_direct_connection(base_url):
            # 本机和硅基流动直连，保留 TLS 校验
            extra["http_client"] = httpx.Client(trust_env=False)
            extra["http_async_client"] = httpx.AsyncClient(trust_env=False)
        self._client = ChatOpenAI(
            base_url=base_url,
            api_key=api_key or "EMPTY",  # noqa: S106
            model=model,
            temperature=temperature,
            max_tokens=self.max_tokens,
            timeout=settings.llm_timeout_seconds,
            streaming=True,
            **extra,
        )

    @staticmethod
    def build_messages(
        question: str,
        context: str,
        history: list[dict] | None = None,
        hint: str = "",
    ) -> list[BaseMessage]:
        """组装提示词：系统约束 + 历史轮次（可选）+ 本轮资料与问题。

        历史只取最近 6 条、每条截断 300 字：多轮对话的价值在于「指代消解」，
        完整复述历史答案只会挤占参考资料的位置，得不偿失。
        """
        user = (
            f"【参考资料】\n{context}\n\n"
            f"【用户问题】\n{question}\n\n"
            + (f"【作答要求】{hint}\n\n" if hint else "")
            + "请依据上述参考资料作答。**引用格式**：每个结论句后用（《法律全称》第X条）标注；"
            "涉及多部法律时逐条写全称，例如（《劳动合同法》第三十条）、（《保障农民工工资支付条例》第四十一条），"
            "严禁把不同法律的条号合并成「《某法》第X条和第Y条」。"
        )
        messages: list[BaseMessage] = [SystemMessage(content=SYSTEM_PROMPT)]
        for msg in (history or [])[-6:]:
            content = (msg.get("content") or "").strip()
            if not content:
                continue
            clipped = content[:300]
            messages.append(
                HumanMessage(content=clipped) if msg.get("role") == "user" else AIMessage(content=clipped)
            )
        messages.append(HumanMessage(content=user))
        return messages

    def stream(self, messages: list[BaseMessage]) -> Iterator[str]:
        """只对未输出正文的空流补试一次，避免重放已展示的答案。"""
        for attempt in range(2):
            tail = ""
            for chunk in self._client.stream(messages):
                metadata = getattr(chunk, "response_metadata", None) or {}
                text = getattr(chunk, "content", "")
                if metadata.get("finish_reason") == "length" and (tail or text):
                    raise RuntimeError("回答达到输出上限，内容未完整生成，请缩小提问范围。")
                if not isinstance(text, str) or not text:
                    continue
                if not tail and not text.strip():
                    continue
                tail = (tail + text)[-400:]
                if is_degenerate(tail):
                    raise RuntimeError("模型输出重复，已中止生成，请重新提问。")
                yield text
            if tail:
                return
            if not attempt:
                logger.warning("空答案，重试一次：model=%s", self.model)
        raise RuntimeError(f"模型 {self.model} 连续两次返回空答案，请稍后重试。")

    def complete(self, messages: list[BaseMessage]) -> str:
        resp = self._client.invoke(messages)
        return resp.content if isinstance(resp.content, str) else str(resp.content)

    def health(self) -> tuple[bool, str]:
        try:
            resp = self._client.invoke([HumanMessage(content="ping，请只回复 pong")])
            text = resp.content if isinstance(resp.content, str) else ""
            return True, f"模型可用：{self.model}（响应：{text.strip()[:32]}）"
        except Exception as exc:  # noqa: BLE001
            return False, f"模型不可用：{exc}"



def client_from_config(cfg: ModelConfig) -> LLMClient:
    return LLMClient(
        base_url=cfg.base_url,
        api_key=decrypt_secret(cfg.api_key_enc) or "EMPTY",
        model=cfg.model_name,
        temperature=cfg.temperature,
        provider=cfg.provider,
    )


def default_client() -> LLMClient:
    """环境变量里的默认模型源（数据库无可用配置时兜底）。"""
    return LLMClient(
        base_url=settings.default_llm_base_url,
        api_key=settings.default_llm_api_key,
        model=settings.default_llm_model,
        temperature=settings.llm_temperature,
        provider=settings.default_llm_provider,
    )


def resolve_client(db, model_config_id: str | None = None) -> tuple[LLMClient, str]:
    """按指定配置 → 默认配置 → 环境变量顺序解析模型客户端。返回 (client, 模型标识)。"""
    from sqlalchemy import select

    cfg: ModelConfig | None = None
    if model_config_id:
        cfg = db.get(ModelConfig, model_config_id)
    if cfg is None:
        cfg = db.scalars(
            select(ModelConfig)
            .where(ModelConfig.status == ModelStatus.ACTIVE, ModelConfig.is_default.is_(True))
            .limit(1)
        ).first()
    if cfg is None:
        cfg = db.scalars(
            select(ModelConfig).where(ModelConfig.status == ModelStatus.ACTIVE).limit(1)
        ).first()

    if cfg is not None:
        return client_from_config(cfg), f"{cfg.provider}:{cfg.model_name}"
    client = default_client()
    return client, f"{client.provider}:{client.model}"
