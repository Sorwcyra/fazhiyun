from types import SimpleNamespace

import httpx
import pytest

from app.services import auto_memory as mem


@pytest.fixture
def profiles(monkeypatch):
    files = {}
    clock = SimpleNamespace(now=1000)
    monkeypatch.setattr(mem, "time", SimpleNamespace(time=lambda: clock.now))

    def request(uid, method, path, content="", *, automatic=False):
        key = uid, automatic
        if method == "POST":
            files[key] = content
        if method == "DELETE":
            files.pop(key, None)
        return files.get(key, "")

    monkeypatch.setattr(mem.store, "_request", request)
    return clock


@pytest.mark.parametrize(
    "text",
    [
        "假如我是劳动者，怎么申请仲裁？",
        "帮朋友问，我在上海，租金能退吗？",
        "我是张三，我的电话是13800000000",
        "我是租客，不要保存",
        "我不是房东",
        "他说“我是租客”",
    ],
)
def test_do_not_learn(text):
    assert not mem.extract(text)


def test_account_controls(profiles):
    assert not mem.update("a", text="我在上海")[0].items
    mem.update("a", enabled=True)
    state, count = mem.update("a", text="我在重庆租房，我希望先说结论。")
    assert count == 3
    assert state.items["rental"].value == "租客"
    assert not mem.update("b")[0].items
    mem.update("a", text="我是房东。")
    state, _ = mem.update("a", enabled=False, text="我是劳动者")
    assert state.items["rental"].value == "房东"
    assert "employment" not in state.items
    assert mem.recall(state, "租金")[0] == []
    mem.update("a", forget="city")
    assert "city" not in mem.update("a")[0].items
    mem.store.save("a", "长期")
    mem.clear("a")
    assert mem.update("a")[0] == mem.State()
    assert not mem.store.read("a")


def test_expiry(profiles):
    mem.update("a", enabled=True, text="我在北京，我喜欢简洁回答")
    profiles.now += mem.DAY * 29
    assert len(mem.update("a")[0].items) == 2
    profiles.now += mem.DAY
    assert list(mem.update("a")[0].items) == ["detail"]
    profiles.now += mem.DAY * 60
    assert not mem.update("a")[0].items


def test_semantic_and_offline(profiles, monkeypatch):
    state, _ = mem.update("a", enabled=True, text="我是员工，我是租客，以后请分点回答")
    monkeypatch.setattr(mem, "_vectors", lambda texts: [[1, 0], [1, 0], [0, 1]])
    assert mem.recall(state, "工资")[0] == ["回答偏好：分点回答", "曾自述身份：劳动者"]

    def offline(texts):
        raise httpx.ReadTimeout("offline")

    monkeypatch.setattr(mem, "_vectors", offline)
    assert mem.recall(state, "工资") == (["回答偏好：分点回答"], True)
