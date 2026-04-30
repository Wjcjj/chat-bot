import unittest
from unittest.mock import patch

from wechat_llm_bot.http_client import JsonRequest, JsonTransport


class FakeResponse:
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False

    def read(self):
        return b"{}"


class JsonTransportTest(unittest.TestCase):
    def test_request_json_escapes_non_ascii_request_body(self):
        captured = []

        def fake_urlopen(request, timeout):
            captured.append(request)
            return FakeResponse()

        transport = JsonTransport()
        with patch("wechat_llm_bot.http_client.urlopen", side_effect=fake_urlopen):
            transport.request_json(
                JsonRequest(
                    method="POST",
                    url="https://example.test/api",
                    headers={"Content-Type": "application/json"},
                    body={"text": "\u4f60\u597d"},
                    timeout=1,
                )
            )

        body = captured[0].data
        self.assertIn(b"\\u4f60\\u597d", body)
        self.assertNotIn("\u4f60\u597d".encode("utf-8"), body)


if __name__ == "__main__":
    unittest.main()
