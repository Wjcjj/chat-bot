from __future__ import annotations

import base64
import secrets
import uuid
from typing import Any
from urllib.parse import urlencode, urljoin

from .http_client import JsonRequest, JsonTransport


def random_wechat_uin() -> str:
    value = secrets.randbits(32)
    return base64.b64encode(str(value).encode("utf-8")).decode("ascii")


def build_client_version(version: str) -> int:
    parts = []
    for item in version.split(".")[:3]:
        try:
            parts.append(int(item))
        except ValueError:
            parts.append(0)
    while len(parts) < 3:
        parts.append(0)
    major, minor, patch = parts
    return ((major & 0xFF) << 16) | ((minor & 0xFF) << 8) | (patch & 0xFF)


class ILinkClient:
    def __init__(
        self,
        *,
        base_url: str,
        channel_version: str,
        app_id: str = "bot",
        token: str | None = None,
        transport: JsonTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/") + "/"
        self.channel_version = channel_version
        self.app_id = app_id
        self.token = token
        self.transport = transport or JsonTransport()

    def get_bot_qrcode(self, *, bot_type: str, timeout: float = 30) -> dict[str, Any]:
        endpoint = "ilink/bot/get_bot_qrcode?" + urlencode({"bot_type": bot_type})
        return self._get(endpoint, timeout=timeout)

    def get_qrcode_status(self, *, qrcode: str, timeout: float = 35) -> dict[str, Any]:
        endpoint = "ilink/bot/get_qrcode_status?" + urlencode({"qrcode": qrcode})
        return self._get(endpoint, timeout=timeout)

    def get_updates(self, *, get_updates_buf: str, timeout: float = 40) -> dict[str, Any]:
        return self._post(
            "ilink/bot/getupdates",
            {
                "get_updates_buf": get_updates_buf,
                "base_info": self._base_info(),
            },
            timeout=timeout,
        )

    def send_text(self, *, to_user_id: str, context_token: str, text: str, timeout: float = 15) -> dict[str, Any]:
        return self._post(
            "ilink/bot/sendmessage",
            {
                "msg": {
                    "to_user_id": to_user_id,
                    "client_id": str(uuid.uuid4()),
                    "message_type": 2,
                    "message_state": 2,
                    "context_token": context_token,
                    "item_list": [{"type": 1, "text_item": {"text": text}}],
                },
                "base_info": self._base_info(),
            },
            timeout=timeout,
        )

    def _get(self, endpoint: str, *, timeout: float) -> dict[str, Any]:
        return self.transport.request_json(
            JsonRequest(
                method="GET",
                url=urljoin(self.base_url, endpoint),
                headers=self._headers(body=None),
                body=None,
                timeout=timeout,
            )
        )

    def _post(self, endpoint: str, body: dict[str, Any], *, timeout: float) -> dict[str, Any]:
        return self.transport.request_json(
            JsonRequest(
                method="POST",
                url=urljoin(self.base_url, endpoint),
                headers=self._headers(body=body),
                body=body,
                timeout=timeout,
            )
        )

    def _headers(self, *, body: dict[str, Any] | None) -> dict[str, str]:
        headers = {
            "iLink-App-Id": self.app_id,
            "iLink-App-ClientVersion": str(build_client_version(self.channel_version)),
            "X-WECHAT-UIN": random_wechat_uin(),
        }
        if body is not None:
            headers["Content-Type"] = "application/json"
            headers["AuthorizationType"] = "ilink_bot_token"
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return headers

    def _base_info(self) -> dict[str, str]:
        return {"channel_version": self.channel_version}
