import tempfile
import unittest
from pathlib import Path

from wechat_llm_bot.storage import MAX_CONTEXT_MESSAGES, Credentials, JsonStore


class StorageTest(unittest.TestCase):
    def test_saves_credentials_and_cursor(self):
        with tempfile.TemporaryDirectory() as directory:
            store = JsonStore(Path(directory))

            store.save_credentials(Credentials(token="token", base_url="https://example.test", account_id="bot"))
            store.save_cursor("cursor")

            credentials = store.load_credentials()
            self.assertIsNotNone(credentials)
            self.assertEqual(credentials.token, "token")
            self.assertEqual(credentials.base_url, "https://example.test")
            self.assertEqual(credentials.account_id, "bot")
            self.assertEqual(store.load_cursor(), "cursor")

    def test_missing_state_is_empty(self):
        with tempfile.TemporaryDirectory() as directory:
            store = JsonStore(Path(directory))

            self.assertIsNone(store.load_credentials())
            self.assertEqual(store.load_cursor(), "")

    def test_saves_conversation_history_by_chat(self):
        with tempfile.TemporaryDirectory() as directory:
            store = JsonStore(Path(directory))

            store.append_conversation_turn("user@im.wechat", "hello", "hi")

            self.assertEqual(
                store.load_conversation("user@im.wechat"),
                [{"role": "user", "content": "hello"}, {"role": "assistant", "content": "hi"}],
            )
            self.assertEqual(store.load_conversation("other@im.wechat"), [])

    def test_conversation_context_is_capped_but_full_history_is_saved(self):
        with tempfile.TemporaryDirectory() as directory:
            store = JsonStore(Path(directory))

            for index in range(60):
                store.append_conversation_turn("user@im.wechat", f"user {index}", f"assistant {index}")

            messages = store.load_conversation("user@im.wechat")
            summary, context = store.load_conversation_context("user@im.wechat")
            self.assertEqual(len(messages), 120)
            self.assertEqual(summary, "")
            self.assertEqual(len(context), MAX_CONTEXT_MESSAGES)
            self.assertEqual(context[0], {"role": "user", "content": "user 10"})
            self.assertEqual(context[-1], {"role": "assistant", "content": "assistant 59"})

    def test_conversation_summary_update_tracks_messages_outside_context(self):
        with tempfile.TemporaryDirectory() as directory:
            store = JsonStore(Path(directory))

            for index in range(52):
                store.append_conversation_turn("user@im.wechat", f"user {index}", f"assistant {index}")

            update = store.load_conversation_summary_update("user@im.wechat")
            self.assertIsNotNone(update)
            self.assertEqual(update.existing_summary, "")
            self.assertEqual(update.summary_message_count, 4)
            self.assertEqual(len(update.messages), 4)
            self.assertEqual(update.messages[0], {"role": "user", "content": "user 0"})
            store.save_conversation_summary("user@im.wechat", "summary", update.summary_message_count)

            summary, context = store.load_conversation_context("user@im.wechat")
            self.assertEqual(summary, "summary")
            self.assertEqual(len(store.load_conversation("user@im.wechat")), 104)
            self.assertEqual(len(context), MAX_CONTEXT_MESSAGES)
            self.assertIsNone(store.load_conversation_summary_update("user@im.wechat"))


if __name__ == "__main__":
    unittest.main()
