from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


DEFAULT_ILINK_BASE_URL = "https://ilinkai.weixin.qq.com"
DEFAULT_CHANNEL_VERSION = "2.1.7"


def default_state_dir() -> Path:
    configured = os.environ.get("WECHAT_BOT_STATE_DIR")
    if configured:
        return Path(configured).expanduser()

    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        return Path(local_app_data) / "wechat-llm-bot"
    return Path.home() / ".wechat-llm-bot"


def parse_csv(value: str | None) -> set[str]:
    if not value:
        return set()
    return {item.strip() for item in value.split(",") if item.strip()}


def parse_bool(value: str | None, *, default: bool) -> bool:
    if value is None or not value.strip():
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def parse_positive_int(value: str | None, *, default: int) -> int:
    if value is None or not value.strip():
        return default
    try:
        return max(1, int(value))
    except ValueError:
        return default


@dataclass(frozen=True)
class BotConfig:
    state_dir: Path
    ilink_base_url: str
    ilink_bot_type: str
    channel_version: str
    ilink_app_id: str
    allowed_users: set[str]
    poll_error_sleep_seconds: float
    login_poll_interval_seconds: float
    llm_provider: str
    llm_base_url: str
    llm_api_key: str | None
    llm_model: str | None
    system_prompt: str
    web_search_enabled: bool
    web_search_max_results: int
    web_search_timeout_seconds: float
    web_search_provider: str
    google_cse_api_key: str | None
    google_cse_id: str | None
    google_cse_daily_limit: int

    @classmethod
    def from_env(cls) -> "BotConfig":
        return cls(
            state_dir=default_state_dir(),
            ilink_base_url=os.environ.get("WECHAT_BOT_ILINK_BASE_URL", DEFAULT_ILINK_BASE_URL),
            ilink_bot_type=os.environ.get("WECHAT_BOT_TYPE", "3"),
            channel_version=os.environ.get("WECHAT_BOT_CHANNEL_VERSION", DEFAULT_CHANNEL_VERSION),
            ilink_app_id=os.environ.get("WECHAT_BOT_ILINK_APP_ID", "bot"),
            allowed_users=parse_csv(os.environ.get("WECHAT_BOT_ALLOWED_USERS")),
            poll_error_sleep_seconds=float(os.environ.get("WECHAT_BOT_POLL_ERROR_SLEEP_SECONDS", "5")),
            login_poll_interval_seconds=float(os.environ.get("WECHAT_BOT_LOGIN_POLL_INTERVAL_SECONDS", "1")),
            llm_provider=os.environ.get("LLM_PROVIDER", "echo"),
            llm_base_url=os.environ.get("LLM_BASE_URL", "https://api.openai.com/v1"),
            llm_api_key=os.environ.get("LLM_API_KEY"),
            llm_model=os.environ.get("LLM_MODEL"),
            system_prompt=os.environ.get(
                "LLM_SYSTEM_PROMPT",
                "You are a concise, helpful personal assistant replying in the user's language.",
            ),
            web_search_enabled=parse_bool(os.environ.get("WECHAT_BOT_WEB_SEARCH_ENABLED"), default=True),
            web_search_max_results=parse_positive_int(os.environ.get("WECHAT_BOT_WEB_SEARCH_MAX_RESULTS"), default=5),
            web_search_timeout_seconds=float(os.environ.get("WECHAT_BOT_WEB_SEARCH_TIMEOUT_SECONDS", "10")),
            web_search_provider=os.environ.get("WECHAT_BOT_WEB_SEARCH_PROVIDER", "duckduckgo"),
            google_cse_api_key=os.environ.get("GOOGLE_CSE_API_KEY") or os.environ.get("WECHAT_BOT_GOOGLE_CSE_API_KEY"),
            google_cse_id=os.environ.get("GOOGLE_CSE_ID") or os.environ.get("WECHAT_BOT_GOOGLE_CSE_ID"),
            google_cse_daily_limit=parse_positive_int(
                os.environ.get("WECHAT_BOT_GOOGLE_CSE_DAILY_LIMIT")
                or os.environ.get("WECHAT_BOT_GOOGLE_CSE_MONTHLY_LIMIT"),
                default=100,
            ),
        )
