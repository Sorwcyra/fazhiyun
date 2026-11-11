"""回归验证：长江保护法问题 → 检查引用是否按条文编号确定性映射。

跑两次同一问题，对比模型现场写出的条文编号 与 后端映射出的引用 article_no，
确认不再出现 [n] 串号（之前野生动植物↔法律责任被对调的 bug）。
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:18000"
KB_ID = "kb_f4e6ef0a9e994197a3db"  # 中国法律条文库
QUESTION = "长江保护法对生态保护提出了哪些方面的要求？请结合具体条文编号说明。"

_ARTICLE_RE = re.compile(r"第\s*[一二三四五六七八九十百千零〇\d]+\s*条")


def req(method, path, body=None, token=None, raw=False):
    h = {"Content-Type": "application/json"}
    if token:
        h["Authorization"] = "Bearer " + token
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(BASE + path, data=data, headers=h, method=method)
    try:
        resp = urllib.request.urlopen(r, timeout=120)
        if raw:
            return resp.status, resp.read().decode()
        return resp.status, json.loads(resp.read().decode() or "null")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()[:500]


def login():
    s, b = req("POST", "/api/v1/auth/login", {"username": "admin", "password": "admin123"})
    assert s == 200, b
    return b["access_token"]


def new_session(token):
    s, b = req("POST", "/api/v1/chat/sessions", {"kb_id": KB_ID, "title": "回归测试"}, token=token)
    assert s == 201, (s, b)
    return b["id"]


def ask(token, session_id, question):
    """返回 (answer_text, citations, used_article_nos_in_answer)。"""
    s, raw = req(
        "POST",
        "/api/v1/chat/completions",
        {"session_id": session_id, "question": question, "top_n": 6, "score_threshold": 0.0},
        token=token,
        raw=True,
    )
    assert s == 200, (s, raw[:300])
    answer = []
    citations = []
    for block in raw.split("\n\n"):
        if not block.strip():
            continue
        ev = None
        for line in block.splitlines():
            if line.startswith("event:"):
                ev = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                data = json.loads(line.split(":", 1)[1].strip())
                if ev == "message":
                    answer.append(data.get("delta", ""))
                elif ev == "done":
                    citations = data.get("citations", [])
    full = "".join(answer)
    written = _ARTICLE_RE.findall(full)
    return full, citations, written


def main():
    token = login()
    print("logged in")
    for i in range(1, 3):
        sid = new_session(token)
        ans, cits, written = ask(token, sid, QUESTION)
        print(f"\n========== 第 {i} 次回答 ==========")
        print("模型现场写出的条文编号：", written)
        print("后端映射出的引用 article_no：", [c.get("article_no") for c in cits])
        print("引用来源 doc_title：", [c.get("doc_title") for c in cits])
        # 把引用的条号与对应内容片段前 30 字打出来，便于人工核对
        for c in cits:
            print(f"  - [{c.get('index')}] {c.get('article_no')} | {c.get('doc_title')} | {str(c.get('snippet',''))[:30]}")
        print("回答片段：")
        print(ans[:600])


if __name__ == "__main__":
    main()
