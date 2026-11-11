"""并发压测：拿到 QPS 与 P50/P95/P99，而不是靠"感觉挺快"。

两种模式：

    # 1) HTTP 层吞吐（不需要登录、不烧 LLM 额度）—— 验证线程池与多 worker
    uv run python scripts/loadtest.py --target health -c 50 -n 2000

    # 2) 真实问答链路（会调用 LLM，慢且花钱，需要先拿 token 和 session）
    uv run python scripts/loadtest.py --target chat -c 5 -n 20 \\
        --token <JWT> --session-id <ses_xxx>

为什么要自己写而不是用 locust：这里只需要「固定并发 + 固定请求数 + 分位数」，
locust 要起 Web UI 和额外依赖，反而更重。httpx 的 asyncio 客户端足够。

注意 SSE 必须用 stream 方式读完整条流，否则测出来的只是「首字节延迟」，
不是「一个完整回答的耗时」。
"""

from __future__ import annotations

import argparse
import asyncio
import statistics
import sys
import time

import httpx


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    k = max(0, min(len(ordered) - 1, int(round((pct / 100) * len(ordered) + 0.5)) - 1))
    return ordered[k]


async def _one(
    client: httpx.AsyncClient, url: str, method: str, body: dict | None, headers: dict
) -> tuple[float, bool]:
    """发一次请求并读完整个响应体（含 SSE 流），返回 (耗时秒, 是否成功)。"""
    started = time.perf_counter()
    ok = False
    try:
        request = client.build_request(method, url, json=body, headers=headers)
        response = await client.send(request, stream=True)
        try:
            async for _ in response.aiter_bytes():
                pass
            ok = response.status_code < 400
        finally:
            await response.aclose()
    except Exception:  # noqa: BLE001 —— 连接失败/超时都计入失败
        ok = False
    return time.perf_counter() - started, ok


async def _run(
    url: str, method: str, body: dict | None, headers: dict, concurrency: int, total: int
) -> tuple[list[float], int, float]:
    """固定并发跑 total 次请求。

    并发必须用 Semaphore 卡住：`asyncio.gather` 一次性创建 total 个协程，
    不限制的话 2000 个请求会同时涌向服务端，测出来的是「连接池排队时间」，
    不是真实并发表现（第一版就踩了这个坑，P50 直接飙到 117 秒）。
    """
    sem = asyncio.Semaphore(concurrency)
    limits = httpx.Limits(max_connections=concurrency + 10, max_keepalive_connections=concurrency)
    timeout = httpx.Timeout(connect=10.0, read=300.0, write=10.0, pool=30.0)

    async with httpx.AsyncClient(limits=limits, timeout=timeout) as client:

        async def task() -> tuple[float, bool]:
            async with sem:
                return await _one(client, url, method, body, headers)

        started = time.perf_counter()
        results = await asyncio.gather(*(task() for _ in range(total)))
        elapsed = time.perf_counter() - started

    latencies = [r[0] for r in results]
    failures = sum(1 for r in results if not r[1])
    return latencies, failures, elapsed


def main() -> int:
    parser = argparse.ArgumentParser(description="法智云并发压测")
    parser.add_argument("--base-url", default="http://127.0.0.1:18000")
    parser.add_argument("--target", choices=("health", "chat"), default="health")
    parser.add_argument("-c", "--concurrency", type=int, default=50)
    parser.add_argument("-n", "--requests", type=int, default=2000)
    parser.add_argument("--token", default="", help="chat 模式必填：登录拿到的 JWT")
    parser.add_argument("--session-id", default="", help="chat 模式必填：会话 ID")
    parser.add_argument("--question", default="试用期最长可以约定多久")
    args = parser.parse_args()

    headers: dict = {}
    body: dict | None = None

    if args.target == "health":
        url, method = f"{args.base_url}/healthz", "GET"
    else:
        if not args.token or not args.session_id:
            print("chat 模式需要 --token 与 --session-id", file=sys.stderr)
            return 2
        url, method = f"{args.base_url}/api/v1/chat/completions", "POST"
        headers = {"Authorization": f"Bearer {args.token}", "Content-Type": "application/json"}
        body = {"session_id": args.session_id, "question": args.question}

    latencies, failures, elapsed = asyncio.run(
        _run(url, method, body, headers, args.concurrency, args.requests)
    )

    ms = [v * 1000 for v in latencies]
    ok = len(ms) - failures
    print("—" * 56)
    print(f"并发 {args.concurrency}   请求 {len(ms)}   成功 {ok}   失败 {failures}")
    print(f"QPS  {ok / elapsed:.1f}   （墙钟 {elapsed:.2f}s）")
    print(
        f"延迟 P50 {statistics.median(ms):.0f}ms   "
        f"P95 {_percentile(ms, 95):.0f}ms   "
        f"P99 {_percentile(ms, 99):.0f}ms   "
        f"max {max(ms):.0f}ms"
    )
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
