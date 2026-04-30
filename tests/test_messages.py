import unittest

from wechat_llm_bot.messages import extract_text_messages


class MessagesTest(unittest.TestCase):
    def test_extracts_finished_user_text_message(self):
        raw = [
            {
                "message_type": 1,
                "message_state": 2,
                "from_user_id": "user@im.wechat",
                "to_user_id": "bot@im.bot",
                "context_token": "ctx",
                "message_id": "123",
                "group_id": "group",
                "item_list": [{"type": 1, "text_item": {"text": "hello"}}],
            }
        ]

        messages = extract_text_messages(raw)

        self.assertEqual(len(messages), 1)
        self.assertEqual(messages[0].from_user_id, "user@im.wechat")
        self.assertEqual(messages[0].text, "hello")
        self.assertEqual(messages[0].message_id, 123)
        self.assertEqual(messages[0].group_id, "group")

    def test_skips_bot_incomplete_and_non_text_messages(self):
        raw = [
            {"message_type": 2, "context_token": "ctx", "item_list": [{"type": 1, "text_item": {"text": "bot"}}]},
            {"message_type": 1, "message_state": 1, "context_token": "ctx", "item_list": [{"type": 1}]},
            {"message_type": 1, "message_state": 2, "context_token": "ctx", "item_list": [{"type": 2}]},
        ]

        self.assertEqual(extract_text_messages(raw), [])

    def test_joins_multiple_text_items(self):
        raw = [
            {
                "message_type": 1,
                "message_state": 2,
                "from_user_id": "user",
                "context_token": "ctx",
                "item_list": [
                    {"type": 1, "text_item": {"text": "hello"}},
                    {"type": 1, "text_item": {"text": "world"}},
                ],
            }
        ]

        self.assertEqual(extract_text_messages(raw)[0].text, "hello\nworld")


if __name__ == "__main__":
    unittest.main()
