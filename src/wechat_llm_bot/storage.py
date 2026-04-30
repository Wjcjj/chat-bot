from __future__ import annotations

import hashlib
import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any


MAX_CONTEXT_MESSAGES = 100


@dataclass(frozen=True)
class Credentials:
    token: str
    base_url: str
    account_id: str | None = None
    user_id: str | None = None


@dataclass(frozen=True)
class ConversationSnapshot:
    summary: str
    summary_message_count: int
    messages: list[dict[str, str]]


@dataclass(frozen=True)
class ConversationSummaryUpdate:
    existing_summary: str
    summary_message_count: int
    messages: list[dict[str, str]]


class JsonStore:
    def __init__(self, state_dir: Path) -> None:
        self.state_dir = state_dir
        self.credentials_path = state_dir / "credentials.json"
        self.cursor_path = state_dir / "cursor.json"
        self.conversations_dir = state_dir / "conversations"

    def load_credentials(self) -> Credentials | None:
        data = self._read_json(self.credentials_path)
        token = str(data.get("token") or "").strip()
        base_url = str(data.get("base_url") or "").strip()
        if not token or not base_url:
            return None
        return Credentials(
            token=token,
            base_url=base_url,
            account_id=self._optional_str(data.get("account_id")),
            user_id=self._optional_str(data.get("user_id")),
        )

    def save_credentials(self, credentials: Credentials) -> None:
        self._write_json(self.credentials_path, asdict(credentials), private=True)

    def load_cursor(self) -> str:
        data = self._read_json(self.cursor_path)
        return str(data.get("get_updates_buf") or "")

    def save_cursor(self, get_updates_buf: str) -> None:
        self._write_json(self.cursor_path, {"get_updates_buf": get_updates_buf}, private=False)

    def load_conversation(self, chat_id: str) -> list[dict[str, str]]:
        return self.load_conversation_snapshot(chat_id).messages

    def load_conversation_context(self, chat_id: str) -> tuple[str, list[dict[str, str]]]:
        snapshot = self.load_conversation_snapshot(chat_id)
        return snapshot.summary, snapshot.messages[-MAX_CONTEXT_MESSAGES:]

    def load_conversation_snapshot(self, chat_id: str) -> ConversationSnapshot:
        data = self._read_json(self._conversation_path(chat_id))
        summary = str(data.get("summary") or "").strip()
        summary_message_count = self._non_negative_int(data.get("summary_message_count"))
        messages = self._clean_messages(data.get("messages"))
        summary_message_count = min(summary_message_count, len(messages))
        return ConversationSnapshot(summary=summary, summary_message_count=summary_message_count, messages=messages)

    def load_conversation_summary_update(self, chat_id: str) -> ConversationSummaryUpdate | None:
        snapshot = self.load_conversation_snapshot(chat_id)
        cutoff = max(0, len(snapshot.messages) - MAX_CONTEXT_MESSAGES)
        if cutoff <= snapshot.summary_message_count:
            return None
        return ConversationSummaryUpdate(
            existing_summary=snapshot.summary,
            summary_message_count=cutoff,
            messages=snapshot.messages[snapshot.summary_message_count : cutoff],
        )

    def save_conversation_summary(self, chat_id: str, summary: str, summary_message_count: int) -> None:
        snapshot = self.load_conversation_snapshot(chat_id)
        count = min(max(0, summary_message_count), len(snapshot.messages))
        self._write_conversation(
            chat_id,
            summary=summary.strip(),
            summary_message_count=count,
            messages=snapshot.messages,
        )

    def _clean_messages(self, messages: Any) -> list[dict[str, str]]:
        if not isinstance(messages, list):
            return []
        result: list[dict[str, str]] = []
        for message in messages:
            if not isinstance(message, dict):
                continue
            role = str(message.get("role") or "").strip()
            content = str(message.get("content") or "").strip()
            if role in {"user", "assistant"} and content:
                result.append({"role": role, "content": content})
        return result

    def append_conversation_turn(self, chat_id: str, user_text: str, assistant_text: str) -> None:
        snapshot = self.load_conversation_snapshot(chat_id)
        messages = list(snapshot.messages)
        messages.extend(
            [
                {"role": "user", "content": user_text},
                {"role": "assistant", "content": assistant_text},
            ]
        )
        self._write_conversation(
            chat_id,
            summary=snapshot.summary,
            summary_message_count=snapshot.summary_message_count,
            messages=messages,
        )

    def _write_conversation(
        self,
        chat_id: str,
        *,
        summary: str,
        summary_message_count: int,
        messages: list[dict[str, str]],
    ) -> None:
        self._write_json(
            self._conversation_path(chat_id),
            {
                "chat_id": chat_id,
                "summary": summary,
                "summary_message_count": summary_message_count,
                "messages": messages,
            },
            private=True,
        )

    def _read_json(self, path: Path) -> dict[str, Any]:
        if not path.exists():
            return {}
        with path.open("r", encoding="utf-8") as handle:
            value = json.load(handle)
        if not isinstance(value, dict):
            return {}
        return value

    def _write_json(self, path: Path, value: dict[str, Any], *, private: bool) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = path.with_suffix(f"{path.suffix}.tmp")
        with temp_path.open("w", encoding="utf-8") as handle:
            json.dump(value, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        os.replace(temp_path, path)
        if private:
            try:
                path.chmod(0o600)
            except OSError:
                pass

    @staticmethod
    def _optional_str(value: Any) -> str | None:
        text = str(value or "").strip()
        return text or None

    @staticmethod
    def _non_negative_int(value: Any) -> int:
        try:
            return max(0, int(value))
        except (TypeError, ValueError):
            return 0

    def _conversation_path(self, chat_id: str) -> Path:
        digest = hashlib.sha256(chat_id.encode("utf-8")).hexdigest()
        return self.conversations_dir / f"{digest}.json"
