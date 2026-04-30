from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import date
from html import unescape
from pathlib import Path
from typing import Any, Protocol, Sequence
from urllib.parse import urlencode

from .config import BotConfig
from .http_client import JsonRequest, JsonTransport


LOGGER = logging.getLogger(__name__)

DEFAULT_WEB_SEARCH_ENDPOINT = "https://api.duckduckgo.com/"
DEFAULT_GOOGLE_CSE_ENDPOINT = "https://www.googleapis.com/customsearch/v1"
MAX_WEB_SEARCH_QUERY_CHARS = 300


@dataclass(frozen=True)
class ToolResult:
    name: str
    content: str
    ok: bool
    result_count: int = 0


class Tool(Protocol):
    name: str

    def schema(self) -> dict[str, Any]:
        raise NotImplementedError

    def execute(self, arguments: dict[str, Any]) -> ToolResult:
        raise NotImplementedError


class ToolRegistry:
    def __init__(self, tools: Sequence[Tool]) -> None:
        self._tools = {tool.name: tool for tool in tools}

    def schemas(self) -> list[dict[str, Any]]:
        return [tool.schema() for tool in self._tools.values()]

    def execute(self, name: str, arguments: dict[str, Any]) -> ToolResult:
        tool = self._tools.get(name)
        if tool is None:
            LOGGER.warning("Blocked non-allowlisted tool request tool=%s", name or "<empty>")
            return _error_result(name or "<empty>", "Tool is not allowlisted")
        try:
            result = tool.execute(arguments)
        except Exception:
            LOGGER.exception("Tool execution failed tool=%s", name)
            return _error_result(name, "Tool execution failed")
        LOGGER.info("Tool executed tool=%s ok=%s result_count=%s", result.name, result.ok, result.result_count)
        return result

    def has_tools(self) -> bool:
        return bool(self._tools)


class WebSearchTool:
    name = "web_search"

    def __init__(
        self,
        *,
        endpoint: str = DEFAULT_WEB_SEARCH_ENDPOINT,
        max_results: int = 5,
        timeout: float = 10,
        transport: JsonTransport | None = None,
    ) -> None:
        self.endpoint = endpoint
        self.max_results = max(1, max_results)
        self.timeout = timeout
        self.transport = transport or JsonTransport()

    def schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": "Search the public web for current information when local conversation context is insufficient.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {
                            "type": "string",
                            "description": "A concise search query.",
                        }
                    },
                    "required": ["query"],
                    "additionalProperties": False,
                },
            },
        }

    def execute(self, arguments: dict[str, Any]) -> ToolResult:
        query = str(arguments.get("query") or "").strip()
        if not query:
            return _error_result(self.name, "Missing required query")
        if len(query) > MAX_WEB_SEARCH_QUERY_CHARS:
            return _error_result(self.name, "Query is too long")

        response = self.transport.request_json(
            JsonRequest(
                method="GET",
                url=self._search_url(query),
                headers={"Accept": "application/json", "User-Agent": "wechat-llm-bot/0.1"},
                body=None,
                timeout=self.timeout,
            )
        )
        results = _duckduckgo_results(response, self.max_results)
        content = json.dumps({"query": query, "results": results}, ensure_ascii=False)
        return ToolResult(name=self.name, content=content, ok=True, result_count=len(results))

    def _search_url(self, query: str) -> str:
        separator = "&" if "?" in self.endpoint else "?"
        return (
            f"{self.endpoint}{separator}"
            f"{urlencode({'q': query, 'format': 'json', 'no_html': '1', 'skip_disambig': '1'})}"
        )


class GoogleCustomSearchTool:
    name = "web_search"

    def __init__(
        self,
        *,
        api_key: str | None,
        engine_id: str | None,
        quota: "DailyQuota",
        endpoint: str = DEFAULT_GOOGLE_CSE_ENDPOINT,
        max_results: int = 5,
        timeout: float = 10,
        transport: JsonTransport | None = None,
    ) -> None:
        self.api_key = str(api_key or "").strip()
        self.engine_id = str(engine_id or "").strip()
        self.quota = quota
        self.endpoint = endpoint
        self.max_results = max(1, max_results)
        self.timeout = timeout
        self.transport = transport or JsonTransport()

    def schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": "Search Google Custom Search for current information when local conversation context is insufficient.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {
                            "type": "string",
                            "description": "A concise search query.",
                        }
                    },
                    "required": ["query"],
                    "additionalProperties": False,
                },
            },
        }

    def execute(self, arguments: dict[str, Any]) -> ToolResult:
        query = str(arguments.get("query") or "").strip()
        if not query:
            return _error_result(self.name, "Missing required query")
        if len(query) > MAX_WEB_SEARCH_QUERY_CHARS:
            return _error_result(self.name, "Query is too long")
        if not self.api_key or not self.engine_id:
            return _error_result(self.name, "Google Custom Search is not configured")
        if not self.quota.consume():
            return _error_result(self.name, "Google Custom Search daily quota exhausted")

        response = self.transport.request_json(
            JsonRequest(
                method="GET",
                url=self._search_url(query),
                headers={"Accept": "application/json", "User-Agent": "wechat-llm-bot/0.1"},
                body=None,
                timeout=self.timeout,
            )
        )
        results = _google_custom_search_results(response, self.max_results)
        content = json.dumps({"query": query, "results": results}, ensure_ascii=False)
        return ToolResult(name=self.name, content=content, ok=True, result_count=len(results))

    def _search_url(self, query: str) -> str:
        separator = "&" if "?" in self.endpoint else "?"
        return (
            f"{self.endpoint}{separator}"
            f"{urlencode({'key': self.api_key, 'cx': self.engine_id, 'q': query, 'num': min(self.max_results, 10)})}"
        )


class DailyQuota:
    def __init__(self, path: Path, *, namespace: str, limit: int) -> None:
        self.path = path
        self.namespace = namespace
        self.limit = max(1, limit)

    def consume(self) -> bool:
        today = date.today().isoformat()
        data = self._read()
        item = data.get(self.namespace)
        if not isinstance(item, dict) or item.get("date") != today:
            count = 0
        else:
            count = _non_negative_int(item.get("count"))
        if count >= self.limit:
            LOGGER.warning("Tool quota exhausted provider=%s date=%s limit=%s", self.namespace, today, self.limit)
            return False
        data[self.namespace] = {"date": today, "count": count + 1, "limit": self.limit}
        self._write(data)
        LOGGER.info("Tool quota consumed provider=%s date=%s count=%s limit=%s", self.namespace, today, count + 1, self.limit)
        return True

    def _read(self) -> dict[str, Any]:
        if not self.path.exists():
            return {}
        with self.path.open("r", encoding="utf-8") as handle:
            value = json.load(handle)
        return value if isinstance(value, dict) else {}

    def _write(self, value: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = self.path.with_suffix(f"{self.path.suffix}.tmp")
        with temp_path.open("w", encoding="utf-8") as handle:
            json.dump(value, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        temp_path.replace(self.path)


def build_tool_registry(config: BotConfig) -> ToolRegistry | None:
    if not config.web_search_enabled:
        LOGGER.info("Tool registry disabled")
        return None
    web_search_tool = _build_web_search_tool(config)
    registry = ToolRegistry(
        [
            web_search_tool,
        ]
    )
    LOGGER.info("Tool registry enabled tools=%s", ",".join(tool["function"]["name"] for tool in registry.schemas()))
    return registry


def _build_web_search_tool(config: BotConfig) -> Tool:
    provider = config.web_search_provider.strip().lower()
    if provider in {"duckduckgo", "duckduckgo_instant_answer"}:
        return WebSearchTool(
            max_results=config.web_search_max_results,
            timeout=config.web_search_timeout_seconds,
        )
    if provider in {"google", "google_custom_search", "google_cse"}:
        return GoogleCustomSearchTool(
            api_key=config.google_cse_api_key,
            engine_id=config.google_cse_id,
            quota=DailyQuota(
                config.state_dir / "tool_usage.json",
                namespace="google_custom_search",
                limit=config.google_cse_daily_limit,
            ),
            max_results=config.web_search_max_results,
            timeout=config.web_search_timeout_seconds,
        )
    raise ValueError(f"Unsupported WECHAT_BOT_WEB_SEARCH_PROVIDER: {config.web_search_provider}")


def _google_custom_search_results(response: dict[str, Any], max_results: int) -> list[dict[str, str]]:
    items = response.get("items")
    if not isinstance(items, list):
        return []
    results: list[dict[str, str]] = []
    seen_urls: set[str] = set()
    for item in items:
        if len(results) >= max_results:
            break
        if not isinstance(item, dict):
            continue
        title = _clean_text(item.get("title"))
        url = _clean_text(item.get("link"))
        snippet = _clean_text(item.get("snippet"))
        if title and url:
            _append_result(results, seen_urls, title=title, url=url, snippet=snippet, max_results=max_results)
    return results


def _duckduckgo_results(response: dict[str, Any], max_results: int) -> list[dict[str, str]]:
    results: list[dict[str, str]] = []
    seen_urls: set[str] = set()

    abstract = _clean_text(response.get("AbstractText"))
    abstract_url = _clean_text(response.get("AbstractURL"))
    abstract_title = _clean_text(response.get("Heading")) or "DuckDuckGo instant answer"
    if abstract and abstract_url:
        _append_result(results, seen_urls, title=abstract_title, url=abstract_url, snippet=abstract, max_results=max_results)

    _collect_result_items(response.get("Results"), results, seen_urls, max_results)
    _collect_related_topics(response.get("RelatedTopics"), results, seen_urls, max_results)
    return results[:max_results]


def _collect_related_topics(
    topics: Any,
    results: list[dict[str, str]],
    seen_urls: set[str],
    max_results: int,
) -> None:
    if len(results) >= max_results or not isinstance(topics, list):
        return
    for topic in topics:
        if len(results) >= max_results:
            return
        if not isinstance(topic, dict):
            continue
        nested = topic.get("Topics")
        if isinstance(nested, list):
            _collect_related_topics(nested, results, seen_urls, max_results)
            continue
        text = _clean_text(topic.get("Text"))
        url = _clean_text(topic.get("FirstURL"))
        if text and url:
            _append_result(results, seen_urls, title=text.split(" - ", 1)[0], url=url, snippet=text, max_results=max_results)


def _collect_result_items(items: Any, results: list[dict[str, str]], seen_urls: set[str], max_results: int) -> None:
    if len(results) >= max_results or not isinstance(items, list):
        return
    for item in items:
        if len(results) >= max_results:
            return
        if not isinstance(item, dict):
            continue
        text = _clean_text(item.get("Text"))
        url = _clean_text(item.get("FirstURL"))
        if text and url:
            _append_result(results, seen_urls, title=text.split(" - ", 1)[0], url=url, snippet=text, max_results=max_results)


def _append_result(
    results: list[dict[str, str]],
    seen_urls: set[str],
    *,
    title: str,
    url: str,
    snippet: str,
    max_results: int,
) -> None:
    if len(results) >= max_results or url in seen_urls:
        return
    seen_urls.add(url)
    results.append({"title": title, "url": url, "snippet": snippet})


def _clean_text(value: Any) -> str:
    return unescape(str(value or "")).strip()


def _non_negative_int(value: Any) -> int:
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def _error_result(name: str, message: str) -> ToolResult:
    return ToolResult(name=name, content=json.dumps({"error": message}, ensure_ascii=True), ok=False)
