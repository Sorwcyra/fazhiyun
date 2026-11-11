"""共享 httpx 客户端：连接复用 + 本机地址绕过系统代理。

两个坑都是实测踩出来的：

1. **每次请求新建客户端**：旧实现写的是 `with httpx.Client(...) as client`，
   批量向量化 800+ 批（25956 条 / 32）就新建 800+ 次连接池，keep-alive 全部丢失，
   每批都要重新 TCP 握手 + TLS。改成按「本机 / 远程」两类目标各复用一份。

2. **本机地址不能走系统代理**：本机代理会在透明层 MITM 国内域名，
   `127.0.0.1` 的请求被转给代理后，返回的是自签证书，httpx 直连报
   `self-signed certificate in certificate chain`。llm_gateway 早先已处理，
   embedding / reranker 一直没处理 —— 换成本地 BGE 服务时就会炸。

httpx.Client 官方说明可跨线程共享（内部有连接池锁），所以这里做进程级单例。
"""

from __future__ import annotations

import threading

import httpx

_LOCAL_HINTS = ("127.0.0.1", "localhost", "0.0.0.0", "[::1]")

_lock = threading.Lock()
_clients: dict[bool, httpx.Client] = {}


def is_local_url(url: str) -> bool:
    """判断是否本机地址（本机请求必须绕过系统代理）。"""
    return any(h in (url or "") for h in _LOCAL_HINTS)


def get_client(base_url: str, timeout: float = 60.0) -> httpx.Client:
    """按目标地址取复用的客户端；本机地址禁用环境代理。"""
    local = is_local_url(base_url)
    client = _clients.get(local)
    if client is not None and not client.is_closed:
        return client
    with _lock:
        client = _clients.get(local)
        if client is not None and not client.is_closed:
            return client
        client = httpx.Client(
            timeout=timeout,
            trust_env=not local,
            limits=httpx.Limits(max_connections=16, max_keepalive_connections=8),
        )
        _clients[local] = client
        return client
