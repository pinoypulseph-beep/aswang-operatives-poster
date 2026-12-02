"""A thin wrapper around requests that turns API failures into readable errors."""
from __future__ import annotations

import re
from urllib.parse import urlsplit

import requests

TIMEOUT = 60
_TOKEN_RE = re.compile(r"(access_token=)[^&\s'\"]+")


class ApiError(Exception):
    pass


def _where(url: str) -> str:
    parts = urlsplit(url)  # drop the query string: it can contain tokens
    return f"{parts.netloc}{parts.path}"


def call(method: str, url: str, **kwargs) -> requests.Response:
    try:
        resp = requests.request(method, url, timeout=TIMEOUT, **kwargs)
    except requests.RequestException as e:
        reason = _TOKEN_RE.sub(r"\1***", str(e))
        raise ApiError(f"{method} {_where(url)} failed: {reason}") from None
    if not resp.ok:
        body = _TOKEN_RE.sub(r"\1***", resp.text[:800])
        raise ApiError(f"{method} {_where(url)} returned HTTP {resp.status_code}: {body}")
    return resp
