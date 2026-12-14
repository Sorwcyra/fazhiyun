"""One explicit profile per authenticated account in a dedicated OpenViking workspace."""

from hashlib import sha256

import httpx

from app.core.config import settings


class Unavailable(Exception):
    pass


def enabled() -> bool:
    return bool(settings.openviking_url)


def _request(uid: str, method: str, path: str, content: str = "", *, automatic: bool = False) -> str:
    if not enabled() or not uid:
        raise Unavailable
    key = sha256(uid.encode()).hexdigest()
    uri = f"viking://~/memories/fazhiyun/{key}.md"
    if automatic:
        uri = uri.removesuffix(".md") + "-auto.json"
    headers = {"X-OpenViking-Account": "fazhiyun", "X-OpenViking-User": key[:32]}
    if settings.openviking_api_key:
        headers["X-API-Key"] = settings.openviking_api_key
    params = {"uri": uri}
    options = {"params": params}
    if method == "POST":
        options = {"json": dict(params, mode="replace", content=content, defer_processing=True)}
    try:
        response = httpx.request(
            method,
            settings.openviking_url.rstrip("/") + "/api/v1/" + path,
            headers=headers,
            # Persisting or deleting a file can take longer than an interactive read.
            timeout=httpx.Timeout(2.0, read=2.0 if method == "GET" else 12.0),
            trust_env=False,
            **options,
        )
        data = response.json()
        if not isinstance(data, dict):
            raise Unavailable
        if (
            response.status_code == 404
            and method != "POST"
            and (isinstance(data.get("error"), dict) and data["error"].get("code") == "NOT_FOUND")
        ):
            return ""
        response.raise_for_status()
        if data.get("status") != "ok":
            raise Unavailable
        if method == "GET":
            value = data.get("result")
            if not isinstance(value, str) or len(value) > (12000 if automatic else 800):
                raise Unavailable
            return value
        return ""
    except (httpx.HTTPError, ValueError) as exc:
        raise Unavailable from exc


def read(uid: str) -> str:
    return _request(uid, "GET", "content/read") if enabled() else ""


def save(uid: str, content: str) -> None:
    if content:
        _request(uid, "POST", "content/write", content)
    else:
        _request(uid, "DELETE", "fs")
