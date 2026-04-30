from __future__ import annotations

import argparse
import logging
from pathlib import Path
from typing import Sequence

from .auth import Authenticator
from .bot import BotService
from .config import BotConfig
from .env import load_dotenv
from .logging_config import configure_logging
from .llm import build_llm
from .storage import JsonStore
from .tools import build_tool_registry


LOGGER = logging.getLogger(__name__)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run a personal WeChat iLink LLM bot.")
    parser.add_argument("command", choices=["login", "run", "once"], help="Command to execute.")
    parser.add_argument("--force", action="store_true", help="Force a fresh QR login.")
    parser.add_argument("--log-level", default="INFO", help="Python logging level.")
    parser.add_argument("--log-file", help="Path to the rotating runtime log file.")
    args = parser.parse_args(argv)

    try:
        loaded_env_keys = load_dotenv()
        log_path = configure_logging(args.log_level, Path(args.log_file).expanduser() if args.log_file else None)
        config = BotConfig.from_env()
        store = JsonStore(config.state_dir)
        LOGGER.info("Starting command=%s log_file=%s dotenv_keys=%s", args.command, log_path, ",".join(loaded_env_keys) or "<none>")

        if args.command == "login":
            credentials = Authenticator(config, store).login(force=args.force)
            print(f"Login credentials saved under {config.state_dir}")
            if credentials.account_id:
                print(f"Account: {credentials.account_id}")
            LOGGER.info("Login command completed")
            return 0

        llm = build_llm(config)
        tool_registry = build_tool_registry(config)
        service = BotService(config=config, store=store, llm=llm, tool_registry=tool_registry)
        if args.command == "once":
            handled = service.run_once()
            print(f"Handled {handled} message(s).")
            LOGGER.info("Once command completed handled=%s", handled)
            return 0
        LOGGER.info("Entering continuous poll loop")
        service.run_forever()
        return 0
    except KeyboardInterrupt:
        LOGGER.info("Shutdown requested by keyboard interrupt")
        print("Stopped.")
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
