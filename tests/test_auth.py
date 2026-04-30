import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from wechat_llm_bot.auth import Authenticator
from wechat_llm_bot.config import BotConfig
from wechat_llm_bot.storage import JsonStore


class FakeILinkClient:
    def __init__(self, **kwargs):
        self.kwargs = kwargs

    def get_bot_qrcode(self, *, bot_type: str, timeout: float = 30):
        self.bot_type = bot_type
        return {"qrcode": "qr", "url": "https://scan.example/qr"}

    def get_qrcode_status(self, *, qrcode: str, timeout: float = 35):
        self.qrcode = qrcode
        return {
            "status": "confirmed",
            "bot_token": "token",
            "baseurl": "https://ilink.example",
            "bot_id": "bot@im.bot",
            "user_id": "user",
        }


class FakeLoginPage:
    def __init__(self):
        self.completed = False
        self.failed = False
        self.closed = False

    def complete(self):
        self.completed = True

    def fail(self):
        self.failed = True

    def close(self):
        self.closed = True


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


class AuthenticatorTest(unittest.TestCase):
    def test_login_saves_confirmed_credentials(self):
        with tempfile.TemporaryDirectory() as directory:
            state_dir = Path(directory)
            store = JsonStore(state_dir)
            config = make_config(state_dir)
            login_page = FakeLoginPage()

            with patch("wechat_llm_bot.auth.ILinkClient", FakeILinkClient):
                with patch("wechat_llm_bot.auth.open_browser_login", return_value=login_page) as open_login:
                    credentials = Authenticator(config, store).login(force=True)

            self.assertEqual(credentials.token, "token")
            self.assertEqual(credentials.base_url, "https://ilink.example")
            self.assertEqual(credentials.account_id, "bot@im.bot")
            self.assertEqual(store.load_credentials(), credentials)
            self.assertTrue(login_page.completed)
            self.assertFalse(login_page.failed)
            self.assertTrue(login_page.closed)
            open_login.assert_called_once()


if __name__ == "__main__":
    unittest.main()
