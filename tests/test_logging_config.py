import io
import logging
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path

from wechat_llm_bot.http_client import _safe_target
from wechat_llm_bot.logging_config import configure_logging


class LoggingConfigTest(unittest.TestCase):
    def tearDown(self):
        self._close_root_handlers()

    def test_configure_logging_writes_file(self):
        with tempfile.TemporaryDirectory() as directory:
            log_file = Path(directory) / "logs" / "bot.log"

            with redirect_stderr(io.StringIO()):
                configured_path = configure_logging("INFO", log_file)
                logging.getLogger("test").info("hello log")
                for handler in logging.getLogger().handlers:
                    handler.flush()
                self._close_root_handlers()

            self.assertEqual(configured_path, log_file)
            self.assertIn("hello log", log_file.read_text(encoding="utf-8"))

    def test_safe_http_target_omits_query_values(self):
        target = _safe_target("https://example.test/ilink/bot/get_qrcode_status?qrcode=secret-token")

        self.assertEqual(target, "https://example.test/ilink/bot/get_qrcode_status?keys=qrcode")
        self.assertNotIn("secret-token", target)

    @staticmethod
    def _close_root_handlers():
        root = logging.getLogger()
        for handler in list(root.handlers):
            handler.close()
            root.removeHandler(handler)


if __name__ == "__main__":
    unittest.main()
