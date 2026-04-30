from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any
from urllib.error import HTTPError as UrlHttpError
from urllib.parse import parse_qsl, urlsplit
from urllib.request import Request, urlopen


LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class JsonRequest:
    method: str
    url: str
    headers: dict[str, str]
    body: dict[str, Any] | None
    timeout: float


class JsonHttpError(RuntimeError):
    pass


class JsonTransport:
    def request_json(self, request: JsonRequest) -> dict[str, Any]:
        LOGGER.debug("HTTP request method=%s target=%s", request.method, _safe_target(request.url))
        body_bytes = None
        headers = dict(request.headers)
        if request.body is not None:
            body_bytes = json.dumps(request.body).encode("utf-8")
            headers["Content-Length"] = str(len(body_bytes))

        urllib_request = Request(
            request.url,
            data=body_bytes,
            headers=headers,
            method=request.method,
        )
        try:
            with urlopen(urllib_request, timeout=request.timeout) as response:
                raw = response.read().decode("utf-8")
        except UrlHttpError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            LOGGER.warning("HTTP request failed method=%s target=%s status=%s", request.method, _safe_target(request.url), exc.code)
            raise JsonHttpError(f"HTTP {exc.code}: {detail}") from exc

        if not raw.strip():
            LOGGER.debug("HTTP response empty target=%s", _safe_target(request.url))
            return {}
        parsed = json.loads(raw)
        if not isinstance(parsed, dict):
            raise JsonHttpError(f"Expected JSON object from {request.url}")
        LOGGER.debug("HTTP response keys target=%s keys=%s", _safe_target(request.url), ",".join(parsed.keys()) or "<none>")
        return parsed


def _safe_target(url: str) -> str:
    parsed = urlsplit(url)
    query_keys = [key for key, _value in parse_qsl(parsed.query, keep_blank_values=True)]
    query_suffix = f"?keys={','.join(query_keys)}" if query_keys else ""
    return f"{parsed.scheme}://{parsed.netloc}{parsed.path}{query_suffix}"
