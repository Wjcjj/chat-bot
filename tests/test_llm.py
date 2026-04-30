import unittest

from wechat_llm_bot.http_client import JsonRequest
from wechat_llm_bot.llm import WEB_SEARCH_NOTICE, EchoLLM, OpenAICompatibleLLM
from wechat_llm_bot.tools import ToolResult


class FakeTransport:
    def __init__(self, response):
        self.responses = list(response if isinstance(response, list) else [response])
        self.requests = []

    def request_json(self, request: JsonRequest):
        self.requests.append(request)
        return self.responses.pop(0)


class FakeToolRegistry:
    def __init__(self):
        self.calls = []

    def has_tools(self):
        return True

    def schemas(self):
        return [
            {
                "type": "function",
                "function": {
                    "name": "web_search",
                    "parameters": {"type": "object", "properties": {"query": {"type": "string"}}},
                },
            }
        ]

    def execute(self, name, arguments):
        self.calls.append({"name": name, "arguments": arguments})
        return ToolResult(name=name, content='{"results":[{"title":"Result"}]}', ok=True, result_count=1)


class LLMTest(unittest.TestCase):
    def test_echo_llm(self):
        self.assertEqual(EchoLLM().reply("hello"), "\u6536\u5230\uff1ahello")

    def test_openai_compatible_llm_request_and_response(self):
        transport = FakeTransport({"choices": [{"message": {"content": "hi"}}]})
        llm = OpenAICompatibleLLM(
            base_url="https://llm.example/v1",
            api_key="key",
            model="model",
            system_prompt="system",
            transport=transport,
        )

        self.assertEqual(llm.reply("hello"), "hi")
        request = transport.requests[0]
        self.assertEqual(request.url, "https://llm.example/v1/chat/completions")
        self.assertEqual(request.headers["Authorization"], "Bearer key")
        self.assertEqual(request.body["model"], "model")
        self.assertEqual(request.body["messages"][0]["role"], "system")
        self.assertEqual(request.body["messages"][1]["content"], "hello")

    def test_openai_compatible_llm_includes_history(self):
        transport = FakeTransport({"choices": [{"message": {"content": "hi"}}]})
        llm = OpenAICompatibleLLM(
            base_url="https://llm.example/v1",
            api_key="key",
            model="model",
            system_prompt="system",
            transport=transport,
        )

        llm.reply(
            "new question",
            history=[
                {"role": "user", "content": "old question"},
                {"role": "assistant", "content": "old answer"},
            ],
            memory_summary="remember this",
        )

        messages = transport.requests[0].body["messages"]
        self.assertEqual(
            messages,
            [
                {"role": "system", "content": "system"},
                {"role": "system", "content": "Long-term conversation memory:\nremember this"},
                {"role": "user", "content": "old question"},
                {"role": "assistant", "content": "old answer"},
                {"role": "user", "content": "new question"},
            ],
        )

    def test_openai_compatible_llm_summarizes_messages(self):
        transport = FakeTransport({"choices": [{"message": {"content": "updated summary"}}]})
        llm = OpenAICompatibleLLM(
            base_url="https://llm.example/v1",
            api_key="key",
            model="model",
            system_prompt="system",
            transport=transport,
        )

        summary = llm.summarize(
            existing_summary="old summary",
            messages=[
                {"role": "user", "content": "remember my project"},
                {"role": "assistant", "content": "noted"},
            ],
        )

        self.assertEqual(summary, "updated summary")
        request = transport.requests[0]
        self.assertEqual(request.url, "https://llm.example/v1/chat/completions")
        self.assertEqual(request.body["model"], "model")
        messages = request.body["messages"]
        self.assertEqual(messages[0]["role"], "system")
        self.assertIn("old summary", messages[1]["content"])
        self.assertIn("remember my project", messages[1]["content"])

    def test_openai_compatible_llm_runs_web_search_tool_call(self):
        transport = FakeTransport(
            [
                {
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": "",
                                "reasoning_content": "I need fresh information.",
                                "tool_calls": [
                                    {
                                        "id": "call_1",
                                        "type": "function",
                                        "function": {
                                            "name": "web_search",
                                            "arguments": '{"query":"current python release"}',
                                        },
                                    }
                                ],
                            }
                        }
                    ]
                },
                {"choices": [{"message": {"role": "assistant", "content": "Python result summary"}}]},
            ]
        )
        tools = FakeToolRegistry()
        llm = OpenAICompatibleLLM(
            base_url="https://llm.example/v1",
            api_key="key",
            model="model",
            system_prompt="system",
            transport=transport,
        )

        reply = llm.reply("look this up", tools=tools)

        self.assertEqual(reply, f"{WEB_SEARCH_NOTICE}\n\nPython result summary")
        self.assertEqual(tools.calls, [{"name": "web_search", "arguments": {"query": "current python release"}}])
        first_body = transport.requests[0].body
        self.assertEqual(first_body["tools"][0]["function"]["name"], "web_search")
        self.assertEqual(first_body["tool_choice"], "auto")
        self.assertEqual(first_body["messages"][0]["content"], "system")
        self.assertIn("Tool use policy", first_body["messages"][1]["content"])
        self.assertIn("Use web_search only", first_body["messages"][1]["content"])
        second_messages = transport.requests[1].body["messages"]
        self.assertEqual(second_messages[-2]["role"], "assistant")
        self.assertEqual(second_messages[-2]["reasoning_content"], "I need fresh information.")
        self.assertEqual(second_messages[-1]["role"], "tool")
        self.assertEqual(second_messages[-1]["tool_call_id"], "call_1")

    def test_openai_compatible_llm_runs_dsml_web_search_tool_call(self):
        transport = FakeTransport(
            [
                {
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": (
                                    '< | | DSML | | tool_calls> < | | DSML | | invoke name="web_search"> '
                                    '< | | DSML | | parameter name="query" string="true">'
                                    "2025 World Snooker Championship winner"
                                    "</| | DSML | | parameter> </| | DSML | | invoke> </| | DSML | | tool_calls>"
                                ),
                            }
                        }
                    ]
                },
                {"choices": [{"message": {"role": "assistant", "content": "赵心童赢得了 2025 年世锦赛冠军。"}}]},
            ]
        )
        tools = FakeToolRegistry()
        llm = OpenAICompatibleLLM(
            base_url="https://llm.example/v1",
            api_key="key",
            model="model",
            system_prompt="system",
            transport=transport,
        )

        reply = llm.reply("啊，2025年不是已经拿了世锦赛冠军吗", tools=tools)

        self.assertEqual(reply, f"{WEB_SEARCH_NOTICE}\n\n赵心童赢得了 2025 年世锦赛冠军。")
        self.assertEqual(
            tools.calls,
            [{"name": "web_search", "arguments": {"query": "2025 World Snooker Championship winner"}}],
        )
        second_messages = transport.requests[1].body["messages"]
        self.assertEqual(second_messages[-2]["role"], "assistant")
        self.assertIsNone(second_messages[-2]["content"])
        self.assertEqual(second_messages[-2]["tool_calls"][0]["id"], "dsml_call_1")
        self.assertEqual(second_messages[-2]["tool_calls"][0]["function"]["name"], "web_search")
        self.assertEqual(second_messages[-1]["role"], "tool")
        self.assertEqual(second_messages[-1]["tool_call_id"], "dsml_call_1")

    def test_openai_compatible_llm_does_not_return_dsml_after_tool_round_limit(self):
        dsml_content = (
            '< | | DSML | | tool_calls> < | | DSML | | invoke name="web_search"> '
            '< | | DSML | | parameter name="query" string="true">'
            "who won the 2025 world snooker championship"
            "</| | DSML | | parameter> </| | DSML | | invoke> </| | DSML | | tool_calls>"
        )
        transport = FakeTransport(
            [
                {"choices": [{"message": {"role": "assistant", "content": dsml_content}}]},
                {"choices": [{"message": {"role": "assistant", "content": dsml_content}}]},
                {"choices": [{"message": {"role": "assistant", "content": dsml_content}}]},
                {"choices": [{"message": {"role": "assistant", "content": dsml_content}}]},
            ]
        )
        tools = FakeToolRegistry()
        llm = OpenAICompatibleLLM(
            base_url="https://llm.example/v1",
            api_key="key",
            model="model",
            system_prompt="system",
            transport=transport,
        )

        reply = llm.reply("啊，2025年不是已经拿了世锦赛冠军吗", tools=tools)

        self.assertNotIn("DSML", reply)
        self.assertIn("\u65e0\u6cd5\u53ef\u9760\u786e\u8ba4", reply)
        self.assertEqual(len(tools.calls), 3)


if __name__ == "__main__":
    unittest.main()
