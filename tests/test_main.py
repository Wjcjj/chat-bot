import io
import logging
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from wechat_llm_bot.config import BotConfig
from wechat_llm_bot.main import main


def make_config(state_dir: Path) -> BotConfig:
    return BotConfig(
        state_dir=state_dir,
        ilink_base_url="https://example.test",
        ilink_bot_type="3",
        channel_version="2.1.7",
        ilink_app_id="bot",
        allowed_users=set(),
        poll_error_sleep_seconds=0,
        login_poll_interval_seconds=0,
        llm_provider="echo",
        llm_base_url="https://llm.example/v1",
        llm_api_key=None,
        llm_model=None,
        system_prompt="system",
        web_search_enabled=True,
        web_search_max_results=5,
        web_search_timeout_seconds=10,
        web_search_provider="duckduckgo",
        google_cse_api_key=None,
        google_cse_id=None,
        google_cse_daily_limit=100,
    )


class MainTest(unittest.TestCase):
    def tearDown(self):
        self._close_root_handlers()

    def test_run_handles_keyboard_interrupt_without_traceback(self):
        with tempfile.TemporaryDirectory() as directory:
            state_dir = Path(directory) / "state"
            log_file = Path(directory) / "bot.log"
            stdout = io.StringIO()
            stderr = io.StringIO()

            with (
                patch("wechat_llm_bot.main.BotConfig.from_env", return_value=make_config(state_dir)),
                patch("wechat_llm_bot.main.build_llm", return_value=object()),
                patch("wechat_llm_bot.main.BotService") as service_class,
                redirect_stdout(stdout),
                redirect_stderr(stderr),
            ):
                service_class.return_value.run_forever.side_effect = KeyboardInterrupt

                code = main(["run", "--log-file", str(log_file)])

            self._close_root_handlers()
            self.assertEqual(code, 130)
            self.assertIn("Stopped.", stdout.getvalue())
            self.assertNotIn("Traceback", stderr.getvalue())
            self.assertIn("Shutdown requested by keyboard interrupt", log_file.read_text(encoding="utf-8"))

    @staticmethod
    def _close_root_handlers():
        root = logging.getLogger()
        for handler in list(root.handlers):
            handler.close()
            root.removeHandler(handler)


if __name__ == "__main__":
    unittest.main()
