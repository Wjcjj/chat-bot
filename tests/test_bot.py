import tempfile
import unittest
from pathlib import Path

from wechat_llm_bot.bot import BotService
from wechat_llm_bot.config import BotConfig
from wechat_llm_bot.storage import JsonStore


class FakeILink:
    def __init__(self, response):
        self.response = response
        self.sent = []

    def get_updates(self, *, get_updates_buf: str, timeout: float = 40):
        self.requested_cursor = get_updates_buf
        return self.response

    def send_text(self, *, to_user_id: str, context_token: str, text: str, timeout: float = 15):
        self.sent.append({"to_user_id": to_user_id, "context_token": context_token, "text": text})
        return {}


class FakeLLM:
    def __init__(self):
        self.histories = []
        self.memory_summaries = []
        self.summary_calls = []
        self.tool_registries = []

    def reply(self, user_text: str, *, history=None, memory_summary=None, tools=None) -> str:
        self.histories.append(list(history or []))
        self.memory_summaries.append(memory_summary)
        self.tool_registries.append(tools)
        return f"llm:{user_text}"

    def summarize(self, *, existing_summary: str, messages) -> str:
        self.summary_calls.append({"existing_summary": existing_summary, "messages": list(messages)})
        return "updated summary"


def make_config(state_dir: Path, allowed_users=None) -> BotConfig:
    return BotConfig(
        state_dir=state_dir,
        ilink_base_url="https://example.test",
        ilink_bot_type="3",
        channel_version="2.1.7",
        ilink_app_id="bot",
        allowed_users=set(allowed_users or []),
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


class BotServiceTest(unittest.TestCase):
    def test_empty_poll_does_not_log_info_noise(self):
        with tempfile.TemporaryDirectory() as directory:
            state_dir = Path(directory)
            store = JsonStore(state_dir)
            ilink = FakeILink({"ret": 0, "get_updates_buf": "new", "msgs": []})
            service = BotService(
                config=make_config(state_dir),
                store=store,
                llm=FakeLLM(),
                ilink_client=ilink,
            )

            with self.assertNoLogs("wechat_llm_bot.bot", level="INFO"):
                self.assertEqual(service.run_once(), 0)

    def test_run_once_replies_and_persists_cursor(self):
        with tempfile.TemporaryDirectory() as directory:
            state_dir = Path(directory)
            store = JsonStore(state_dir)
            store.save_cursor("old")
            ilink = FakeILink(
                {
                    "ret": 0,
                    "get_updates_buf": "new",
                    "msgs": [
                        {
                            "message_type": 1,
                            "message_state": 2,
                            "from_user_id": "user@im.wechat",
                            "context_token": "ctx",
                            "item_list": [{"type": 1, "text_item": {"text": "hello"}}],
                        }
                    ],
                }
            )
            llm = FakeLLM()
            service = BotService(
                config=make_config(state_dir),
                store=store,
                llm=llm,
                ilink_client=ilink,
            )

            handled = service.run_once()

            self.assertEqual(handled, 1)
            self.assertEqual(ilink.requested_cursor, "old")
            self.assertEqual(store.load_cursor(), "new")
            self.assertEqual(
                ilink.sent,
                [{"to_user_id": "user@im.wechat", "context_token": "ctx", "text": "llm:hello"}],
            )
            self.assertEqual(llm.histories, [[]])
            self.assertEqual(llm.memory_summaries, [""])
            self.assertEqual(llm.summary_calls, [])
            self.assertEqual(
                store.load_conversation("user@im.wechat"),
                [{"role": "user", "content": "hello"}, {"role": "assistant", "content": "llm:hello"}],
            )

    def test_run_once_passes_tool_registry_to_llm(self):
        with tempfile.TemporaryDirectory() as directory:
            state_dir = Path(directory)
            store = JsonStore(state_dir)
            ilink = FakeILink(
                {
                    "ret": 0,
                    "get_updates_buf": "new",
                    "msgs": [
                        {
                            "message_type": 1,
                            "message_state": 2,
                            "from_user_id": "user@im.wechat",
                            "context_token": "ctx",
                            "item_list": [{"type": 1, "text_item": {"text": "search this"}}],
                        }
                    ],
                }
            )
            llm = FakeLLM()
            tool_registry = object()
            service = BotService(
                config=make_config(state_dir),
                store=store,
                llm=llm,
                ilink_client=ilink,
                tool_registry=tool_registry,
            )

            self.assertEqual(service.run_once(), 1)

            self.assertEqual(llm.tool_registries, [tool_registry])

    def test_allowlist_blocks_unknown_user(self):
        with tempfile.TemporaryDirectory() as directory:
            state_dir = Path(directory)
            store = JsonStore(state_dir)
            ilink = FakeILink(
                {
                    "ret": 0,
                    "get_updates_buf": "new",
                    "msgs": [
                        {
                            "message_type": 1,
                            "message_state": 2,
                            "from_user_id": "blocked@im.wechat",
                            "context_token": "ctx",
                            "item_list": [{"type": 1, "text_item": {"text": "hello"}}],
                        }
                    ],
                }
            )
            service = BotService(
                config=make_config(state_dir, allowed_users={"allowed@im.wechat"}),
                store=store,
                llm=FakeLLM(),
                ilink_client=ilink,
            )

            self.assertEqual(service.run_once(), 0)
            self.assertEqual(ilink.sent, [])

    def test_run_once_passes_saved_conversation_history_to_llm(self):
        with tempfile.TemporaryDirectory() as directory:
            state_dir = Path(directory)
            store = JsonStore(state_dir)
            store.append_conversation_turn("user@im.wechat", "old question", "old answer")
            ilink = FakeILink(
                {
                    "ret": 0,
                    "get_updates_buf": "new",
                    "msgs": [
                        {
                            "message_type": 1,
                            "message_state": 2,
                            "from_user_id": "user@im.wechat",
                            "context_token": "ctx",
                            "item_list": [{"type": 1, "text_item": {"text": "new question"}}],
                        }
                    ],
                }
            )
            llm = FakeLLM()
            service = BotService(
                config=make_config(state_dir),
                store=store,
                llm=llm,
                ilink_client=ilink,
            )

            self.assertEqual(service.run_once(), 1)

            self.assertEqual(
                llm.histories,
                [[{"role": "user", "content": "old question"}, {"role": "assistant", "content": "old answer"}]],
            )
            self.assertEqual(llm.memory_summaries, [""])
            self.assertEqual(
                store.load_conversation("user@im.wechat"),
                [
                    {"role": "user", "content": "old question"},
                    {"role": "assistant", "content": "old answer"},
                    {"role": "user", "content": "new question"},
                    {"role": "assistant", "content": "llm:new question"},
                ],
            )

    def test_run_once_uses_context_window_and_updates_summary(self):
        with tempfile.TemporaryDirectory() as directory:
            state_dir = Path(directory)
            store = JsonStore(state_dir)
            for index in range(51):
                store.append_conversation_turn("user@im.wechat", f"user {index}", f"assistant {index}")
            ilink = FakeILink(
                {
                    "ret": 0,
                    "get_updates_buf": "new",
                    "msgs": [
                        {
                            "message_type": 1,
                            "message_state": 2,
                            "from_user_id": "user@im.wechat",
                            "context_token": "ctx",
                            "item_list": [{"type": 1, "text_item": {"text": "new question"}}],
                        }
                    ],
                }
            )
            llm = FakeLLM()
            service = BotService(
                config=make_config(state_dir),
                store=store,
                llm=llm,
                ilink_client=ilink,
            )

            self.assertEqual(service.run_once(), 1)

            self.assertEqual(len(llm.histories[0]), 100)
            self.assertEqual(llm.histories[0][0], {"role": "user", "content": "user 1"})
            self.assertEqual(llm.memory_summaries, [""])
            self.assertEqual(len(llm.summary_calls), 1)
            self.assertEqual(len(llm.summary_calls[0]["messages"]), 4)
            self.assertEqual(llm.summary_calls[0]["messages"][0], {"role": "user", "content": "user 0"})
            snapshot = store.load_conversation_snapshot("user@im.wechat")
            self.assertEqual(len(snapshot.messages), 104)
            self.assertEqual(snapshot.summary, "updated summary")
            self.assertEqual(snapshot.summary_message_count, 4)


if __name__ == "__main__":
    unittest.main()
