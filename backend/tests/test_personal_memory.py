from types import SimpleNamespace

import httpx
import pytest
from pydantic import ValidationError

from app.api.deps import get_manageable_kb
from app.models import User
from app.schemas import PersonalMemory
from app.services import personal_memory as mem
from app.services import rag
from app.utils.enums import Role


def test_profiles(monkeypatch):
    files = {}

    def request(method, url, **kw):
        arg = kw.get("params") or kw["json"]
        key = arg["uri"]
        if method == "POST":
            files[key] = arg["content"]
        elif method == "DELETE":
            files.pop(key, None)
        return httpx.Response(200, request=httpx.Request(method, url),
                              json={"status": "ok", "result": files.get(key, "")})

    monkeypatch.setattr(mem.settings, "openviking_url", "http://test")
    monkeypatch.setattr(httpx, "request", request)
    mem.save("a", "重庆")
    mem.save("b", "北京")
    assert mem.read("a") == "重庆"
    mem.save("a", "")
    assert not mem.read("a") and mem.read("b") == "北京"
    with pytest.raises(ValidationError):
        PersonalMemory(content="test", user_id="b")


def test_timeout(monkeypatch):
    def timeout(*args, **kwargs):
        raise httpx.ReadTimeout("offline")

    monkeypatch.setattr(mem.settings, "openviking_url", "http://test")
    monkeypatch.setattr(httpx, "request", timeout)
    with pytest.raises(mem.Unavailable):
        mem.read("a")


def test_legacy_roles():
    assert Role.ALL == {"user", "sys_admin"}
    db = SimpleNamespace(get=lambda *args: SimpleNamespace(owner_id="other"))
    for role in ("kb_admin", "auditor"):
        user = User(id="u", _role=role)
        assert user.role == "user"
        with pytest.raises(Exception) as error:
            get_manageable_kb("kb", user, db)
        assert error.value.status_code == 403
    assert get_manageable_kb("kb", User(role="sys_admin"), db)


@pytest.mark.parametrize("memory,history", [("重庆", []), ("", [{"role": "user", "content": "背景"}])])
def test_private_answer(monkeypatch, memory, history):
    seen = []
    client = SimpleNamespace(stream=lambda msgs: seen.extend(msgs) or iter(["第一条"]))
    monkeypatch.setattr(rag, "resolve_client", lambda *a: (client, "fake"))
    monkeypatch.setattr(rag.query_rewrite, "needs_rewrite", lambda *a: False)
    for name in ("lookup", "store"):
        monkeypatch.setattr(rag.qa_cache, name, lambda *a: pytest.fail("private cache access"))
    hit = rag.Candidate("chunk", "vector", "第一条 测试", doc_id="doc", article_no="第一条")
    monkeypatch.setattr(rag.rag_service, "retrieve", lambda *a: (1, 1, [hit]))
    monkeypatch.setattr(rag.rag_service, "_doc_titles", lambda *a: {"doc": "测试法"})
    monkeypatch.setattr(rag.citation_svc, "map_answer_citations", lambda *a: [{"id": "doc"}])
    events = list(rag.rag_service.answer_stream(None, "第一条是什么", "kb", history=history, memory=memory))
    assert events[-1]["event"] == "done"
    assert (memory or "背景") in "".join(m.content for m in seen)
