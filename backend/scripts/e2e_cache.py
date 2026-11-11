"""问答缓存端到端验证：同问题连问两次 + 知识变动后缓存失效。

用法：cd backend && uv run python scripts/e2e_cache.py
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:18000"
KB_ID = "kb_f4e6ef0a9e994197a3db"
QUESTION = "长江保护法对生态保护提出了哪些方面的要求？请结合具体条文编号说明。"


def req(method, path, body=None, token=None, raw=False):
    h = {"Content-Type": "application/json"}
    if token:
        h["Authorization"] = "Bearer " + token
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(BASE + path, data=data, headers=h, method=method)
    try:
        resp = urllib.request.urlopen(r, timeout=180)
        return resp.status, (resp.read().decode() if raw else json.loads(resp.read().decode() or "null"))
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()[:300]


def ask(token, session_id, question) -> dict:
    s, raw = req(
        "POST", "/api/v1/chat/completions",
        {"session_id": session_id, "question": question, "top_n": 6, "score_threshold": 0.0},
        token=token, raw=True,
    )
    assert s == 200, (s, raw[:300])
    done = {}
    for block in raw.split("\n\n"):
        for line in block.splitlines():
            if line.startswith("data:"):
                d = json.loads(line.split(":", 1)[1].strip())
                if isinstance(d, dict) and "latency_ms" in d:
                    done = d
    return done


def main() -> int:
    parser = argparse.ArgumentParser(description="问答缓存端到端验证")
    parser.add_argument("--kb-id", default=KB_ID, help="目标知识库 ID（默认：中国法律条文库）")
    args = parser.parse_args()
    kb_id = args.kb_id

    s, b = req("POST", "/api/v1/auth/login", {"username": "admin", "password": "admin123"})
    assert s == 200, b
    tok = b["access_token"]

    sys.path.insert(0, ".")
    from app.services.qa_cache import bump_kb_epoch

    # 先失效一次，确保从「冷缓存」开始测（Redis 可能残留上一轮的缓存）
    bump_kb_epoch(kb_id)
    print(f"（已先 bump epoch，确保冷缓存开局；目标知识库 {kb_id}）\n")

    ok = True

    # 第 1 次：应未命中
    s, sess = req("POST", "/api/v1/chat/sessions", {"kb_id": kb_id, "title": "缓存自测1"}, token=tok)
    t0 = time.perf_counter()
    d1 = ask(tok, sess["id"], QUESTION)
    wall1 = time.perf_counter() - t0
    print(f"第 1 次：cached={d1.get('cached')} latency={d1.get('latency_ms')}ms 墙钟={wall1:.2f}s")
    if d1.get("cached"):
        print("  ❌ 第一次不应命中缓存")
        ok = False
    else:
        print("  ✓ 未命中，走了完整链路")

    # 第 2 次（换个会话，排除会话缓存）：应命中
    s, sess = req("POST", "/api/v1/chat/sessions", {"kb_id": kb_id, "title": "缓存自测2"}, token=tok)
    t0 = time.perf_counter()
    d2 = ask(tok, sess["id"], QUESTION)
    wall2 = time.perf_counter() - t0
    print(f"第 2 次：cached={d2.get('cached')} latency={d2.get('latency_ms')}ms 墙钟={wall2:.2f}s")
    if not d2.get("cached"):
        print("  ❌ 第二次应命中缓存")
        ok = False
    else:
        print("  ✓ 命中缓存")
        if wall2 < wall1:
            print(f"  ✓ 提速 {wall1 / max(wall2, 0.001):.0f}x")
        else:
            print("  ⚠️ 命中但没变快（网络/序列化开销？）")

    # 答案一致性
    if d1.get("answer") and d1["answer"] == d2.get("answer"):
        print("  ✓ 两次答案完全一致")
    else:
        print("  ❌ 两次答案不一致")
        ok = False

    # 引用也一致
    a1 = [c.get("article_no") for c in d1.get("citations", [])]
    a2 = [c.get("article_no") for c in d2.get("citations", [])]
    print(f"  引用：{a1} vs {a2}")
    if a1 != a2:
        print("  ❌ 引用不一致")
        ok = False

    print("\n==== 缓存失效测试 ====")
    # 直接 bump epoch（模拟知识库变动，等价于导文档/改知识块/删文档）
    bump_kb_epoch(kb_id)
    print("已 bump epoch（模拟知识库变动）")

    s, sess = req("POST", "/api/v1/chat/sessions", {"kb_id": kb_id, "title": "缓存自测3"}, token=tok)
    d3 = ask(tok, sess["id"], QUESTION)
    print(f"第 3 次：cached={d3.get('cached')} latency={d3.get('latency_ms')}ms")
    if d3.get("cached"):
        print("  ❌ 知识变动后仍在用旧缓存")
        ok = False
    else:
        print("  ✓ 旧缓存已失效，重新走了完整链路")

    print("\n==== 结论 ====")
    print("✅ 全部通过" if ok else "❌ 存在问题，见上")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
