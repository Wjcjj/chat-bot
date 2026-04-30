from __future__ import annotations

import logging
import time
from typing import Any

from .browser_login import extract_qrcode_value, open_browser_login
from .config import BotConfig
from .ilink import ILinkClient
from .storage import Credentials, JsonStore


LOGGER = logging.getLogger(__name__)


class LoginFailed(RuntimeError):
    pass


class Authenticator:
    def __init__(self, config: BotConfig, store: JsonStore) -> None:
        self.config = config
        self.store = store

    def login(self, *, force: bool = False) -> Credentials:
        existing = self.store.load_credentials()
        if existing and not force:
            LOGGER.info("Using existing saved credentials")
            return existing

        LOGGER.info("Starting QR login force=%s", force)
        client = ILinkClient(
            base_url=self.config.ilink_base_url,
            channel_version=self.config.channel_version,
            app_id=self.config.ilink_app_id,
        )
        qrcode_response = client.get_bot_qrcode(bot_type=self.config.ilink_bot_type)
        LOGGER.info("Received QR login response keys=%s", ",".join(_flatten_keys(qrcode_response)) or "<none>")
        qrcode = _required_str(qrcode_response, "qrcode", fallback=extract_qrcode_value(qrcode_response))
        login_page = open_browser_login(qrcode_response, self.config.state_dir)

        try:
            last_status = ""
            while True:
                status = client.get_qrcode_status(qrcode=qrcode)
                status_text = str(status.get("status") or "").strip().lower()
                if status_text != last_status:
                    LOGGER.info("QR login status changed status=%s", status_text or "<empty>")
                    last_status = status_text
                if status_text == "confirmed":
                    credentials = _credentials_from_status(status, default_base_url=self.config.ilink_base_url)
                    self.store.save_credentials(credentials)
                    login_page.complete()
                    LOGGER.info("QR login confirmed and credentials saved")
                    return credentials
                if status_text in {"expired", "canceled", "cancelled", "failed"}:
                    login_page.fail()
                    LOGGER.warning("QR login failed status=%s", status_text)
                    raise LoginFailed(f"QR login failed with status: {status_text}")
                time.sleep(self.config.login_poll_interval_seconds)
        finally:
            login_page.close()


def _credentials_from_status(status: dict[str, Any], *, default_base_url: str) -> Credentials:
    token = _required_str(status, "bot_token")
    base_url = str(status.get("baseurl") or status.get("base_url") or default_base_url).strip()
    return Credentials(
        token=token,
        base_url=base_url,
        account_id=_optional_str(status.get("bot_user_id") or status.get("bot_id") or status.get("account_id")),
        user_id=_optional_str(status.get("user_id") or status.get("from_user_id")),
    )


def _required_str(data: dict[str, Any], key: str, *, fallback: str | None = None) -> str:
    value = _optional_str(data.get(key) or fallback)
    if not value:
        raise LoginFailed(f"Login response missing {key}")
    return value


def _optional_str(value: Any) -> str | None:
    text = str(value or "").strip()
    return text or None


def _flatten_keys(data: Any, prefix: str = "") -> list[str]:
    if not isinstance(data, dict):
        return []
    keys: list[str] = []
    for key, value in data.items():
        path = f"{prefix}.{key}" if prefix else str(key)
        keys.append(path)
        if isinstance(value, dict):
            keys.extend(_flatten_keys(value, path))
    return keys
