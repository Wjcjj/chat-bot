from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from html import unescape
from typing import Any, Protocol, Sequence
from urllib.parse import urljoin

from .config import BotConfig
from .http_client import JsonRequest, JsonTransport
from .tools import ToolRegistry


LOGGER = logging.getLogger(__name__)


SUMMARY_SYSTEM_PROMPT = (
    "You maintain a concise long-term memory summary for a personal assistant. "
    "Update the existing summary with durable facts, user preferences, ongoing tasks, "
    "decisions, and unresolved follow-ups from the new dialogue. Do not invent facts."
)
TOOL_USE_POLICY_PROMPT = (
    "Tool use policy: Use web_search only for current, recent, time-sensitive, or externally verifiable "
    "information such as news, prices, schedules, laws, product versions, API docs, or facts likely to have changed. "
    "Do not use web_search for simple reasoning, translation, writing, coding from provided context, personal "
    "conversation memory, or stable general knowledge. Keep search queries concise and avoid private or sensitive "
    "user data. If search results are insufficient, say so instead of inventing details."
)
TOOL_MARKUP_FALLBACK = (
    "\u6211\u5c1d\u8bd5\u4f7f\u7528\u641c\u7d22\u5de5\u5177\uff0c"
    "\u4f46\u6ca1\u6709\u62ff\u5230\u8db3\u591f\u53ef\u7528\u7684\u7ed3\u679c\uff0c"
    "\u6682\u65f6\u65e0\u6cd5\u53ef\u9760\u786e\u8ba4\u3002"
)
WEB_SEARCH_NOTICE = "\uff08\u5df2\u4f7f\u7528 web_search \u68c0\u7d22\u7f51\u9875\uff09"
MAX_TOOL_CALL_ROUNDS = 3


@dataclass(frozen=True)
class LLMToolCall:
    call_id: str
    name: str
    arguments: dict[str, Any]
    raw: dict[str, Any]
    synthetic: bool = False


class LLM(Protocol):
    def reply(
        self,
        user_text: str,
        *,
        history: Sequence[dict[str, str]] | None = None,
        memory_summary: str | None = None,
        tools: ToolRegistry | None = None,
    ) -> str:
        raise NotImplementedError

    def summarize(self, *, existing_summary: str, messages: Sequence[dict[str, str]]) -> str:
        raise NotImplementedError


class EchoLLM:
    def reply(
        self,
        user_text: str,
        *,
        history: Sequence[dict[str, str]] | None = None,
        memory_summary: str | None = None,
        tools: ToolRegistry | None = None,
    ) -> str:
        return f"\u6536\u5230\uff1a{user_text}"

    def summarize(self, *, existing_summary: str, messages: Sequence[dict[str, str]]) -> str:
        return existing_summary


class OpenAICompatibleLLM:
    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        system_prompt: str,
        transport: JsonTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/") + "/"
        self.api_key = api_key
        self.model = model
        self.system_prompt = system_prompt
        self.transport = transport or JsonTransport()

    def reply(
        self,
        user_text: str,
        *,
        history: Sequence[dict[str, str]] | None = None,
        memory_summary: str | None = None,
        tools: ToolRegistry | None = None,
    ) -> str:
        messages = self._messages(user_text, history or [], memory_summary=memory_summary)
        if tools is None or not tools.has_tools():
            return self._text_reply(messages)

        messages.insert(1, {"role": "system", "content": TOOL_USE_POLICY_PROMPT})
        tool_schemas = tools.schemas()
        web_search_used = False
        for _round_index in range(MAX_TOOL_CALL_ROUNDS):
            response = self._chat(messages, tools=tool_schemas)
            message = _first_choice_message(response)
            tool_calls = _tool_calls(message)
            if not tool_calls:
                text = _message_text(message)
                if not text:
                    raise RuntimeError("LLM response did not contain text")
                if _looks_like_tool_markup(text):
                    LOGGER.warning("LLM returned unhandled tool-call markup instead of final text")
                    return TOOL_MARKUP_FALLBACK
                return _with_web_search_notice(text) if web_search_used else text

            LOGGER.info("LLM requested tool calls count=%s", len(tool_calls))
            messages.append(_assistant_tool_call_message(message, tool_calls))
            for tool_call in tool_calls:
                result = tools.execute(tool_call.name, tool_call.arguments)
                if result.name == "web_search" and result.ok:
                    web_search_used = True
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tool_call.call_id,
                        "name": tool_call.name,
                        "content": result.content,
                    }
                )

        LOGGER.warning("LLM tool call round limit reached rounds=%s", MAX_TOOL_CALL_ROUNDS)
        messages.append(
            {
                "role": "system",
                "content": "Tool call limit reached. Answer using the available tool results without calling tools again.",
            }
        )
        text = self._text_reply(messages, tool_markup_fallback=TOOL_MARKUP_FALLBACK)
        if web_search_used and text != TOOL_MARKUP_FALLBACK:
            return _with_web_search_notice(text)
        return text

    def summarize(self, *, existing_summary: str, messages: Sequence[dict[str, str]]) -> str:
        response = self._chat(
            [
                {"role": "system", "content": SUMMARY_SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": _summary_update_prompt(existing_summary, messages),
                },
            ]
        )
        text = _first_choice_text(response)
        if not text:
            raise RuntimeError("LLM summary response did not contain text")
        return text

    def _text_reply(
        self,
        messages: Sequence[dict[str, Any]],
        *,
        tool_markup_fallback: str | None = None,
    ) -> str:
        response = self._chat(messages)
        text = _first_choice_text(response)
        if not text:
            raise RuntimeError("LLM response did not contain text")
        if _looks_like_tool_markup(text):
            LOGGER.warning("LLM returned tool-call markup instead of text")
            if tool_markup_fallback is not None:
                return tool_markup_fallback
            raise RuntimeError("LLM response contained tool-call markup instead of text")
        return text

    def _chat(self, messages: Sequence[dict[str, Any]], *, tools: Sequence[dict[str, Any]] | None = None) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": self.model,
            "messages": list(messages),
        }
        if tools:
            body["tools"] = list(tools)
            body["tool_choice"] = "auto"
        return self.transport.request_json(
            JsonRequest(
                method="POST",
                url=urljoin(self.base_url, "chat/completions"),
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {self.api_key}",
                },
                body=body,
                timeout=60,
            )
        )

    def _messages(
        self,
        user_text: str,
        history: Sequence[dict[str, str]],
        *,
        memory_summary: str | None,
    ) -> list[dict[str, str]]:
        messages = [{"role": "system", "content": self.system_prompt}]
        if memory_summary:
            messages.append({"role": "system", "content": f"Long-term conversation memory:\n{memory_summary.strip()}"})
        for item in history:
            role = str(item.get("role") or "").strip()
            content = str(item.get("content") or "").strip()
            if role in {"user", "assistant"} and content:
                messages.append({"role": role, "content": content})
        messages.append({"role": "user", "content": user_text})
        return messages


def build_llm(config: BotConfig) -> LLM:
    provider = config.llm_provider.strip().lower()
    if provider == "echo":
        LOGGER.info("Using echo LLM provider")
        return EchoLLM()
    if provider == "openai_compatible":
        if not config.llm_api_key or not config.llm_model:
            raise ValueError("LLM_API_KEY and LLM_MODEL are required for LLM_PROVIDER=openai_compatible")
        LOGGER.info("Using OpenAI-compatible LLM provider model=%s", config.llm_model)
        return OpenAICompatibleLLM(
            base_url=config.llm_base_url,
            api_key=config.llm_api_key,
            model=config.llm_model,
            system_prompt=config.system_prompt,
        )
    raise ValueError(f"Unsupported LLM_PROVIDER: {config.llm_provider}")


def _summary_update_prompt(existing_summary: str, messages: Sequence[dict[str, str]]) -> str:
    existing = existing_summary.strip() or "<empty>"
    return (
        "Existing memory summary:\n"
        f"{existing}\n\n"
        "New dialogue messages to fold into the summary:\n"
        f"{_format_messages(messages)}\n\n"
        "Return only the updated memory summary."
    )


def _format_messages(messages: Sequence[dict[str, str]]) -> str:
    lines: list[str] = []
    for item in messages:
        role = str(item.get("role") or "").strip()
        content = str(item.get("content") or "").strip()
        if role in {"user", "assistant"} and content:
            lines.append(f"{role}: {content}")
    return "\n".join(lines) or "<empty>"


def _first_choice_text(response: dict[str, Any]) -> str:
    return _message_text(_first_choice_message(response))


def _first_choice_message(response: dict[str, Any]) -> dict[str, Any]:
    choices = response.get("choices")
    if not isinstance(choices, list) or not choices:
        return {}
    first = choices[0]
    if not isinstance(first, dict):
        return {}
    message = first.get("message")
    if not isinstance(message, dict):
        return {}
    return message


def _message_text(message: dict[str, Any]) -> str:
    content = message.get("content")
    if isinstance(content, str):
        return content.strip()
    return ""


def _looks_like_tool_markup(text: str) -> bool:
    return "DSML" in text and "invoke" in text


def _with_web_search_notice(text: str) -> str:
    if text.startswith(WEB_SEARCH_NOTICE):
        return text
    return f"{WEB_SEARCH_NOTICE}\n\n{text}"


def _tool_calls(message: dict[str, Any]) -> list[LLMToolCall]:
    raw_tool_calls = message.get("tool_calls")
    if not isinstance(raw_tool_calls, list):
        return _dsml_tool_calls(_message_text(message))
    tool_calls: list[LLMToolCall] = []
    for raw_tool_call in raw_tool_calls:
        if not isinstance(raw_tool_call, dict):
            continue
        call_id = str(raw_tool_call.get("id") or "").strip()
        function = raw_tool_call.get("function")
        if not call_id or not isinstance(function, dict):
            continue
        name = str(function.get("name") or "").strip()
        if not name:
            continue
        tool_calls.append(
            LLMToolCall(
                call_id=call_id,
                name=name,
                arguments=_tool_arguments(function.get("arguments")),
                raw=raw_tool_call,
            )
        )
    if tool_calls:
        return tool_calls
    return _dsml_tool_calls(_message_text(message))


def _dsml_tool_calls(content: str) -> list[LLMToolCall]:
    if "DSML" not in content or "invoke" not in content:
        return []

    tool_calls: list[LLMToolCall] = []
    invoke_pattern = re.compile(
        _dsml_open_pattern("invoke") + r"(?P<attrs>[^>]*)>(?P<body>.*?)" + _dsml_close_pattern("invoke"),
        re.DOTALL | re.IGNORECASE,
    )
    parameter_pattern = re.compile(
        _dsml_open_pattern("parameter") + r"(?P<attrs>[^>]*)>(?P<value>.*?)" + _dsml_close_pattern("parameter"),
        re.DOTALL | re.IGNORECASE,
    )
    for invoke in invoke_pattern.finditer(content):
        name = _attribute_value(invoke.group("attrs"), "name")
        if not name:
            continue
        arguments: dict[str, Any] = {}
        for parameter in parameter_pattern.finditer(invoke.group("body")):
            parameter_name = _attribute_value(parameter.group("attrs"), "name")
            if parameter_name:
                arguments[parameter_name] = unescape(parameter.group("value")).strip()
        call_id = f"dsml_call_{len(tool_calls) + 1}"
        tool_calls.append(
            LLMToolCall(
                call_id=call_id,
                name=name,
                arguments=arguments,
                raw={
                    "id": call_id,
                    "type": "function",
                    "function": {
                        "name": name,
                        "arguments": json.dumps(arguments, ensure_ascii=False),
                    },
                },
                synthetic=True,
            )
        )
    if tool_calls:
        LOGGER.info("LLM returned DSML tool call content count=%s", len(tool_calls))
    return tool_calls


def _dsml_open_pattern(tag: str) -> str:
    return rf"<\s*\|\s*\|\s*DSML\s*\|\s*\|\s*{tag}\b"


def _dsml_close_pattern(tag: str) -> str:
    return rf"</\s*\|\s*\|\s*DSML\s*\|\s*\|\s*{tag}\s*>"


def _attribute_value(attributes: str, name: str) -> str:
    match = re.search(rf'\b{re.escape(name)}\s*=\s*"([^"]*)"', attributes)
    return unescape(match.group(1)).strip() if match else ""


def _tool_arguments(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if not isinstance(value, str) or not value.strip():
        return {}
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError:
        return {}
    if not isinstance(parsed, dict):
        return {}
    return parsed


def _assistant_tool_call_message(message: dict[str, Any], tool_calls: Sequence[LLMToolCall]) -> dict[str, Any]:
    assistant_message: dict[str, Any] = {
        "role": "assistant",
        "content": None if any(tool_call.synthetic for tool_call in tool_calls) else message.get("content"),
        "tool_calls": [tool_call.raw for tool_call in tool_calls],
    }
    if "reasoning_content" in message:
        assistant_message["reasoning_content"] = message.get("reasoning_content")
    return assistant_message
