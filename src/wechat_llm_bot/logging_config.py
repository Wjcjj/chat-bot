from __future__ import annotations

import logging
import os
from logging.handlers import RotatingFileHandler
from pathlib import Path


DEFAULT_LOG_FILE = Path("logs") / "wechat-llm-bot.log"
LOG_FORMAT = "%(asctime)s %(levelname)s [%(name)s] %(message)s"


def default_log_file() -> Path:
    configured = os.environ.get("WECHAT_BOT_LOG_FILE")
    if configured:
        return Path(configured).expanduser()
    return DEFAULT_LOG_FILE


def configure_logging(level_name: str, log_file: Path | None = None) -> Path:
    level = getattr(logging, level_name.upper(), logging.INFO)
    path = log_file or default_log_file()
    path.parent.mkdir(parents=True, exist_ok=True)

    formatter = logging.Formatter(LOG_FORMAT)
    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)
    console_handler.setLevel(level)

    file_handler = RotatingFileHandler(
        path,
        maxBytes=1_000_000,
        backupCount=5,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)
    file_handler.setLevel(level)

    root = logging.getLogger()
    root.handlers.clear()
    root.setLevel(level)
    root.addHandler(console_handler)
    root.addHandler(file_handler)
    return path
