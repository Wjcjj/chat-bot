import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from wechat_llm_bot.http_client import JsonRequest
from wechat_llm_bot.tools import DailyQuota, GoogleCustomSearchTool, ToolRegistry, WebSearchTool


class FakeTransport:
    def __init__(self, response):
        self.response = response
        self.requests = []

    def request_json(self, request: JsonRequest):
        self.requests.append(request)
        return self.response


class ToolsTest(unittest.TestCase):
    def test_registry_exposes_only_allowlisted_web_search_schema(self):
        registry = ToolRegistry([WebSearchTool(transport=FakeTransport({}))])

        schemas = registry.schemas()

        self.assertEqual(len(schemas), 1)
        self.assertEqual(schemas[0]["function"]["name"], "web_search")
        self.assertEqual(schemas[0]["function"]["parameters"]["required"], ["query"])

    def test_registry_blocks_non_allowlisted_tool(self):
        registry = ToolRegistry([WebSearchTool(transport=FakeTransport({}))])

        result = registry.execute("delete_files", {"path": "C:\\"})

        self.assertFalse(result.ok)
        self.assertIn("not allowlisted", result.content)

    def test_web_search_uses_structured_json_results(self):
        transport = FakeTransport(
            {
                "Heading": "Python",
                "AbstractText": "Python is a programming language.",
                "AbstractURL": "https://example.test/python",
                "RelatedTopics": [
                    {"Text": "Python docs - Official docs", "FirstURL": "https://example.test/docs"},
                    {"Text": "Python docs - duplicate", "FirstURL": "https://example.test/docs"},
                ],
            }
        )
        tool = WebSearchTool(max_results=2, transport=transport)

        result = tool.execute({"query": "python"})

        self.assertTrue(result.ok)
        self.assertEqual(result.result_count, 2)
        self.assertIn("q=python", transport.requests[0].url)
        payload = json.loads(result.content)
        self.assertEqual(payload["query"], "python")
        self.assertEqual(
            payload["results"],
            [
                {
                    "title": "Python",
                    "url": "https://example.test/python",
                    "snippet": "Python is a programming language.",
                },
                {
                    "title": "Python docs",
                    "url": "https://example.test/docs",
                    "snippet": "Python docs - Official docs",
                },
            ],
        )

    def test_web_search_rejects_missing_query(self):
        tool = WebSearchTool(transport=FakeTransport({}))

        result = tool.execute({})

        self.assertFalse(result.ok)
        self.assertIn("Missing required query", result.content)

    def test_google_custom_search_uses_items_results(self):
        transport = FakeTransport(
            {
                "items": [
                    {
                        "title": "World Snooker Championship",
                        "link": "https://example.test/snooker",
                        "snippet": "The 2025 winner was Zhao Xintong.",
                    },
                    {
                        "title": "Duplicate",
                        "link": "https://example.test/snooker",
                        "snippet": "Duplicate should be removed.",
                    },
                    {
                        "title": "Second result",
                        "link": "https://example.test/second",
                        "snippet": "More context.",
                    },
                ]
            }
        )
        with tempfile.TemporaryDirectory() as directory:
            quota = DailyQuota(Path(directory) / "tool_usage.json", namespace="google_custom_search", limit=100)
            tool = GoogleCustomSearchTool(
                api_key="api-key",
                engine_id="engine-id",
                quota=quota,
                max_results=2,
                transport=transport,
            )

            result = tool.execute({"query": "2025 world snooker championship winner"})

        self.assertTrue(result.ok)
        self.assertEqual(result.result_count, 2)
        query = parse_qs(urlsplit(transport.requests[0].url).query)
        self.assertEqual(query["key"], ["api-key"])
        self.assertEqual(query["cx"], ["engine-id"])
        self.assertEqual(query["q"], ["2025 world snooker championship winner"])
        self.assertEqual(query["num"], ["2"])
        payload = json.loads(result.content)
        self.assertEqual(
            payload["results"],
            [
                {
                    "title": "World Snooker Championship",
                    "url": "https://example.test/snooker",
                    "snippet": "The 2025 winner was Zhao Xintong.",
                },
                {
                    "title": "Second result",
                    "url": "https://example.test/second",
                    "snippet": "More context.",
                },
            ],
        )

    def test_google_custom_search_daily_quota_blocks_extra_request(self):
        transport = FakeTransport({"items": []})
        with tempfile.TemporaryDirectory() as directory:
            quota = DailyQuota(Path(directory) / "tool_usage.json", namespace="google_custom_search", limit=1)
            tool = GoogleCustomSearchTool(
                api_key="api-key",
                engine_id="engine-id",
                quota=quota,
                transport=transport,
            )

            first = tool.execute({"query": "first"})
            second = tool.execute({"query": "second"})

        self.assertTrue(first.ok)
        self.assertFalse(second.ok)
        self.assertIn("daily quota exhausted", second.content)
        self.assertEqual(len(transport.requests), 1)

    def test_daily_quota_resets_when_date_changes(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "tool_usage.json"
            path.write_text(
                json.dumps({"google_custom_search": {"date": "2000-01-01", "count": 100, "limit": 100}}),
                encoding="utf-8",
            )
            quota = DailyQuota(path, namespace="google_custom_search", limit=100)

            self.assertTrue(quota.consume())

            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(data["google_custom_search"]["date"], date.today().isoformat())
            self.assertEqual(data["google_custom_search"]["count"], 1)

    def test_google_custom_search_requires_configuration(self):
        transport = FakeTransport({"items": []})
        with tempfile.TemporaryDirectory() as directory:
            quota = DailyQuota(Path(directory) / "tool_usage.json", namespace="google_custom_search", limit=1)
            tool = GoogleCustomSearchTool(
                api_key=None,
                engine_id=None,
                quota=quota,
                transport=transport,
            )

            result = tool.execute({"query": "python"})

        self.assertFalse(result.ok)
        self.assertIn("not configured", result.content)
        self.assertEqual(transport.requests, [])


if __name__ == "__main__":
    unittest.main()
