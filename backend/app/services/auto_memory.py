"""Bounded, opt-in memories. Only normalized user statements enter storage."""

import math
import re
import time
from threading import RLock

import httpx
from pydantic import BaseModel, Field, ValidationError

from app.core.config import settings
from app.services import personal_memory as store

_LOCKS = [RLock() for _ in range(64)]
DAY = 86400
TOPICS = {
    "劳动者": ("employment", "劳动者 工资 劳动合同 解雇 加班 仲裁"),
    "用人单位": ("employment", "用人单位 员工 招聘 劳动合同 解除"),
    "租客": ("rental", "租客 租房 房东 房租 押金 租赁合同"),
    "房东": ("rental", "房东 租赁 租金 房屋 退租"),
    "消费者": ("consumer", "消费者 购物 退款 维权 商品质量"),
    "学生": ("education", "学生 学校 教育 实习 校园"),
    "个体工商户": ("business", "个体工商户 营业执照 经营 税务"),
}
ALIASES = {
    "员工": "劳动者",
    "上班族": "劳动者",
    "打工人": "劳动者",
    "承租人": "租客",
    "出租人": "房东",
    "大学生": "学生",
}
PLACES = (
    "北京 上海 天津 重庆 成都 武汉 杭州 南京 深圳 广州 西安 长沙 郑州 济南 青岛 昆明 "
    "苏州 厦门 合肥 福州 南昌 沈阳 哈尔滨 长春 南宁 贵阳 太原 石家庄 兰州 海口 西宁 "
    "拉萨 乌鲁木齐 呼和浩特 银川 香港 澳门 大连 宁波 佛山 东莞 无锡 温州 珠海"
).split()
STYLES = {
    "先说结论": "先说结论",
    "先给结论": "先说结论",
    "简洁": "简洁回答",
    "简短": "简洁回答",
    "详细": "详细解释",
    "通俗": "用通俗语言解释",
    "分点": "分点回答",
    "列出法条": "列出法条依据",
}


class Item(BaseModel):
    value: str = Field(max_length=48)
    expires: int


class State(BaseModel):
    enabled: bool = False
    items: dict[str, Item] = Field(default_factory=dict, max_length=12)


def extract(text: str) -> dict[str, str]:
    result = {}
    if re.search(
        r"假如|假设|如果|比如|例如|代问|帮.*问|不要记|别记|不记录|不要保存|不保存|不希望.*记|忘掉|忘记|不要存|不想.*记|[“”「」『』\"《》]",
        text,
    ):
        return result
    for part in re.split(r"[，,。！!；;\n]", text[:1600]):
        part = part.strip()
        combined = re.fullmatch(r"我(?:目前|现在)?在([\u4e00-\u9fa5]{2,5}?)市?租房", part)
        if combined and combined[1] in PLACES:
            result.update(city=combined[1], rental="租客")
        role = re.fullmatch(r"我(?:目前|现在)?是(?:一名|一个|个)?([\u4e00-\u9fa5]{2,8})", part)
        if role:
            value = ALIASES.get(role[1], role[1])
            if value in TOPICS:
                result[TOPICS[value][0]] = value
        city = re.fullmatch(
            r"我(?:目前|现在|长期)?(?:住在|在|居住在|搬到|定居在)([\u4e00-\u9fa5]{2,5}?)(?:市)?(?:工作|生活|居住|了)?",
            part,
        )
        if city and city[1] in PLACES:
            result["city"] = city[1]
        style = re.fullmatch(
            r"(?:我希望|我喜欢|以后请|今后请|请以后|我偏好|以后回答|请记住我喜欢)(?:你)?(?:回答时|回答|回复)?(.{2,10})",
            part,
        )
        if style and not re.search("不|别|吗|？", style[1]):
            for word, value in STYLES.items():
                if word in style[1]:
                    result["detail" if word in ("简洁", "简短", "详细") else "format"] = value
    return result


def update(uid: str, *, enabled=None, forget=None, text="") -> tuple[State, int]:
    with _LOCKS[hash(uid) % len(_LOCKS)]:
        raw = store._request(uid, "GET", "content/read", automatic=True)
        try:
            state = State.model_validate_json(raw) if raw else State()
        except ValidationError as exc:
            raise store.Unavailable from exc
        before = state.model_dump()
        now = int(time.time())
        state.items = {k: v for k, v in state.items.items() if v.expires > now and k != forget}
        if enabled is not None:
            state.enabled = enabled
        changes = extract(text) if text and state.enabled else {}
        for key, value in changes.items():
            days = 90 if key in ("detail", "format") else 30
            state.items[key] = Item(value=value, expires=now + days * DAY)
        if state.model_dump() != before:
            store._request(uid, "POST", "content/write", state.model_dump_json(), automatic=True)
        return state, len(changes)


def clear(uid: str):
    with _LOCKS[hash(uid) % len(_LOCKS)]:
        store._request(uid, "DELETE", "fs", automatic=True)
        store.save(uid, "")


def label(key: str, value: str) -> str:
    if key == "city":
        return "常用地区：" + value
    return ("回答偏好：" if key in ("detail", "format") else "曾自述身份：") + value


def _vectors(texts):
    response = httpx.post(
        settings.memory_embedding_url.rstrip("/") + "/embeddings",
        json={"model": settings.memory_embedding_model, "input": texts},
        timeout=2,
        trust_env=False,
    )
    response.raise_for_status()
    data = sorted(response.json()["data"], key=lambda row: row["index"])
    if [row["index"] for row in data] != list(range(len(texts))):
        raise ValueError
    vectors = []
    for row in data:
        norm = math.hypot(*row["embedding"])
        if not norm or not math.isfinite(norm):
            raise ValueError
        vectors.append([x / norm for x in row["embedding"]])
    return vectors


def recall(state: State, question: str) -> tuple[list[str], bool]:
    styles, candidates = [], []
    if not state.enabled:
        return [], False
    for key, item in state.items.items():
        if item.expires <= time.time():
            continue
        value = item.value
        if key in ("detail", "format"):
            styles.append(label(key, value))
        elif value in TOPICS:
            candidates.append((label(key, value), TOPICS[value][1]))
        elif key == "city":
            candidates.append((label(key, value), value + "市 地方规定 本地标准 最低工资"))
    if not candidates:
        return styles, False
    try:
        query, *rows = _vectors([question[:512]] + [topic for _, topic in candidates])
        ranked = sorted(
            (
                (sum(a * b for a, b in zip(query, row, strict=True)), entry[0])
                for row, entry in zip(rows, candidates, strict=True)
            ),
            reverse=True,
        )
        return styles + [name for score, name in ranked[:2] if score >= 0.45 and score >= ranked[0][0] - 0.08], False
    except (httpx.HTTPError, KeyError, TypeError, ValueError, ArithmeticError):
        return styles, True
