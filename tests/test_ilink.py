import json
import unittest

from wechat_llm_bot.http_client import JsonRequest
from wechat_llm_bot.ilink import ILinkClient, build_client_version


class FakeTransport:
    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []

    def request_json(self, request: JsonRequest):
        self.requests.append(request)
        return self.responses.pop(0)


class ILinkClientTest(unittest.TestCase):
    def test_build_client_version(self):
        self.assertEqual(build_client_version("2.1.7"), 0x00020107)
        self.assertEqual(build_client_version("bad"), 0)

    def test_get_updates_sends_cursor_and_base_info(self):
        transport = FakeTransport([{"ret": 0, "msgs": [], "get_updates_buf": "next"}])
        client = ILinkClient(
            base_url="https://example.test",
            channel_version="2.1.7",
            token="token",
            transport=transport,
        )

        response = client.get_updates(get_updates_buf="cursor")

        self.assertEqual(response["get_updates_buf"], "next")
        request = transport.requests[0]
        self.assertEqual(request.method, "POST")
        self.assertEqual(request.url, "https://example.test/ilink/bot/getupdates")
        self.assertEqual(request.body["get_updates_buf"], "cursor")
        self.assertEqual(request.body["base_info"]["channel_version"], "2.1.7")
        self.assertEqual(request.headers["Authorization"], "Bearer token")
        self.assertEqual(request.headers["AuthorizationType"], "ilink_bot_token")

    def test_send_text_uses_context_token(self):
        transport = FakeTransport([{}])
        client = ILinkClient(
            base_url="https://example.test",
            channel_version="2.1.7",
            token="token",
            transport=transport,
        )

        client.send_text(to_user_id="user@im.wechat", context_token="ctx", text="hello")

        body = transport.requests[0].body
        self.assertEqual(body["msg"]["to_user_id"], "user@im.wechat")
        self.assertRegex(body["msg"]["client_id"], r"^[0-9a-f-]{36}$")
        self.assertEqual(body["msg"]["context_token"], "ctx")
        self.assertEqual(body["msg"]["message_type"], 2)
        self.assertEqual(body["msg"]["message_state"], 2)
        self.assertEqual(body["msg"]["item_list"][0]["text_item"]["text"], "hello")

    def test_http_request_body_is_json_serializable(self):
        transport = FakeTransport([{}])
        client = ILinkClient(
            base_url="https://example.test",
            channel_version="2.1.7",
            token="token",
            transport=transport,
        )

        client.send_text(to_user_id="user", context_token="ctx", text="hello")

        json.dumps(transport.requests[0].body, ensure_ascii=False)


if __name__ == "__main__":
    unittest.main()
