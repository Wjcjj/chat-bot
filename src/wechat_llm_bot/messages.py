from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable


USER_MESSAGE = 1
FINISH_STATE = 2
TEXT_ITEM = 1


@dataclass(frozen=True)
class InboundTextMessage:
    from_user_id: str
    to_user_id: str | None
    context_token: str
    text: str
    message_id: int | None = None
    group_id: str | None = None


def extract_text_messages(messages: Iterable[dict[str, Any]]) -> list[InboundTextMessage]:
    result: list[InboundTextMessage] = []
    for message in messages:
        if message.get("message_type") != USER_MESSAGE:
            continue
        state = message.get("message_state")
        if state is not None and state != FINISH_STATE:
            continue

        from_user_id = _clean_str(message.get("from_user_id"))
        context_token = _clean_str(message.get("context_token"))
        text = _extract_text(message.get("item_list"))
        if not from_user_id or not context_token or not text:
            continue

        result.append(
            InboundTextMessage(
                from_user_id=from_user_id,
                to_user_id=_clean_str(message.get("to_user_id")),
                context_token=context_token,
                text=text,
                message_id=_optional_int(message.get("message_id")),
                group_id=_clean_str(message.get("group_id")),
            )
        )
    return result


def _extract_text(item_list: Any) -> str:
    if not isinstance(item_list, list):
        return ""
    parts: list[str] = []
    for item in item_list:
        if not isinstance(item, dict) or item.get("type") != TEXT_ITEM:
            continue
        text_item = item.get("text_item")
        if isinstance(text_item, dict):
            text = _clean_str(text_item.get("text"))
            if text:
                parts.append(text)
    return "\n".join(parts).strip()


def _clean_str(value: Any) -> str:
    return str(value or "").strip()


def _optional_int(value: Any) -> int | None:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
