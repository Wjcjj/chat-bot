from __future__ import annotations

import logging
import time

from .config import BotConfig
from .ilink import ILinkClient
from .llm import LLM
from .messages import InboundTextMessage, extract_text_messages
from .storage import JsonStore
from .tools import ToolRegistry


LOGGER = logging.getLogger(__name__)


class BotService:
    def __init__(
        self,
        *,
        config: BotConfig,
        store: JsonStore,
        llm: LLM,
        ilink_client: ILinkClient | None = None,
        tool_registry: ToolRegistry | None = None,
    ) -> None:
        self.config = config
        self.store = store
        self.llm = llm
        self._ilink_client = ilink_client
        self.tool_registry = tool_registry

    def run_forever(self) -> None:
        LOGGER.info("Poll loop started")
        while True:
            try:
                self.run_once()
            except KeyboardInterrupt:
                LOGGER.info("Poll loop stopped by keyboard interrupt")
                raise
            except Exception:
                LOGGER.exception("Poll loop failed")
                time.sleep(self.config.poll_error_sleep_seconds)

    def run_once(self) -> int:
        client = self._client()
        cursor = self.store.load_cursor()
        LOGGER.debug("Polling updates cursor_present=%s", bool(cursor))
        response = client.get_updates(get_updates_buf=cursor)
        next_cursor = str(response.get("get_updates_buf") or cursor)
        if next_cursor != cursor:
            self.store.save_cursor(next_cursor)
            LOGGER.debug("Update cursor advanced")

        messages = response.get("msgs")
        if not isinstance(messages, list):
            LOGGER.debug("Poll response contained no message list")
            return 0

        text_messages = extract_text_messages(messages)
        if text_messages:
            LOGGER.info("Poll response received raw_messages=%s text_messages=%s", len(messages), len(text_messages))
        else:
            LOGGER.debug("Poll response received raw_messages=%s text_messages=%s", len(messages), len(text_messages))
        handled = 0
        for message in text_messages:
            if self._is_allowed(message):
                self._handle_text_message(client, message)
                handled += 1
            else:
                LOGGER.info("Ignored message from non-allowlisted user message_id=%s", message.message_id)
        if handled:
            LOGGER.info("Poll cycle completed handled=%s", handled)
        else:
            LOGGER.debug("Poll cycle completed handled=%s", handled)
        return handled

    def _handle_text_message(self, client: ILinkClient, message: InboundTextMessage) -> None:
        LOGGER.info(
            "Handling text message message_id=%s group_message=%s text_chars=%s",
            message.message_id,
            bool(message.group_id),
            len(message.text),
        )
        chat_id = self._chat_id(message)
        memory_summary, history = self.store.load_conversation_context(chat_id)
        reply = self.llm.reply(message.text, history=history, memory_summary=memory_summary, tools=self.tool_registry).strip()
        if not reply:
            reply = "\u6211\u6682\u65f6\u6ca1\u6709\u751f\u6210\u6709\u6548\u56de\u590d\u3002"
        response = client.send_text(to_user_id=message.from_user_id, context_token=message.context_token, text=reply)
        self.store.append_conversation_turn(chat_id, message.text, reply)
        self._refresh_memory_summary(chat_id)
        LOGGER.info(
            "Reply sent message_id=%s reply_chars=%s response_keys=%s context_history=%s summary_present=%s",
            message.message_id,
            len(reply),
            ",".join(response.keys()) or "<empty>",
            len(history),
            bool(memory_summary),
        )

    def _is_allowed(self, message: InboundTextMessage) -> bool:
        if not self.config.allowed_users:
            return True
        return message.from_user_id in self.config.allowed_users

    @staticmethod
    def _chat_id(message: InboundTextMessage) -> str:
        return message.group_id or message.from_user_id

    def _refresh_memory_summary(self, chat_id: str) -> None:
        update = self.store.load_conversation_summary_update(chat_id)
        if update is None:
            return
        try:
            summary = self.llm.summarize(existing_summary=update.existing_summary, messages=update.messages).strip()
        except Exception:
            LOGGER.exception("Conversation summary update failed messages=%s", len(update.messages))
            return
        if not summary:
            LOGGER.warning("Conversation summary update returned empty text messages=%s", len(update.messages))
            return
        self.store.save_conversation_summary(chat_id, summary, update.summary_message_count)
        LOGGER.info(
            "Conversation summary updated summarized_messages=%s summary_message_count=%s",
            len(update.messages),
            update.summary_message_count,
        )

    def _client(self) -> ILinkClient:
        if self._ilink_client is not None:
            return self._ilink_client
        credentials = self.store.load_credentials()
        if credentials is None:
            raise RuntimeError("No credentials found. Run: python -m wechat_llm_bot login")
        LOGGER.info("Creating iLink client from saved credentials")
        self._ilink_client = ILinkClient(
            base_url=credentials.base_url,
            token=credentials.token,
            channel_version=self.config.channel_version,
            app_id=self.config.ilink_app_id,
        )
        return self._ilink_client
