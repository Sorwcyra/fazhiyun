"""共享 HTTP 连接池，本机与硅基流动直连，其余服务沿用环境代理。"""

from __future__ import annotations

import threading
from urllib.parse import urlsplit

import httpx

_LOCAL_HINTS = ("127.0.0.1", "localhost", "0.0.0.0", "[::1]")

_lock = threading.Lock()
_clients: dict[bool, httpx.Client] = {}


def is_local_url(url: str) -> bool:
    """判断是否本机地址（本机请求必须绕过系统代理）。"""
    return any(h in (url or "") for h in _LOCAL_HINTS)


def use_direct_connection(url: str) -> bool:
    return is_local_url(url) or urlsplit(url).hostname == "api.siliconflow.cn"


def get_client(base_url: str, timeout: float = 60.0) -> httpx.Client:
    """按目标地址取复用的客户端；本机地址禁用环境代理。"""
    direct = use_direct_connection(base_url)
    client = _clients.get(direct)
    if client is not None and not client.is_closed:
        return client
    with _lock:
        client = _clients.get(direct)
        if client is not None and not client.is_closed:
            return client
        client = httpx.Client(
            timeout=timeout,
            trust_env=not direct,
            limits=httpx.Limits(max_connections=16, max_keepalive_connections=8),
        )
        _clients[direct] = client
        return client
