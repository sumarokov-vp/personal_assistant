from dataclasses import dataclass
from typing import Any

PRIVATE = "private"
CHANNEL = "channel"
MY_CHAT_MEMBER = "my_chat_member"
MESSAGE_KINDS = frozenset(
    {"message", "edited_message", "channel_post", "edited_channel_post"}
)


@dataclass(frozen=True)
class TelegramUpdate:
    """Апдейт Telegram: вид (`message`, `my_chat_member`…), его объект и чат, если он есть."""

    update_id: int
    kind: str
    payload: dict[str, Any]
    chat: dict[str, Any] | None

    @classmethod
    def parse(cls, raw: dict[str, Any]) -> "TelegramUpdate":
        # Кроме update_id в апдейте ровно одно поле — его вид
        kind = next((key for key in raw if key != "update_id"), "unknown")
        value = raw.get(kind)
        payload = value if isinstance(value, dict) else {}
        chat = payload.get("chat")
        if chat is None and isinstance(payload.get("message"), dict):
            chat = payload["message"].get("chat")  # callback_query
        if not isinstance(chat, dict) or chat.get("id") is None:
            chat = None
        return cls(int(raw.get("update_id") or 0), kind, payload, chat)

    @property
    def chat_id(self) -> int | None:
        return None if self.chat is None else int(self.chat["id"])

    @property
    def is_private(self) -> bool:
        """Личный чат: у него положительный id, даже если type не пришёл."""
        return self.chat is not None and (
            self.chat.get("type") == PRIVATE or int(self.chat["id"]) > 0
        )

    @property
    def is_channel(self) -> bool:
        return self.chat is not None and self.chat.get("type") == CHANNEL

    @property
    def is_message(self) -> bool:
        return self.kind in MESSAGE_KINDS

    @property
    def date(self) -> int | None:
        """Когда появилось сообщение (не правка). Нет даты — None (callback_query)."""
        return self._time("date")

    @property
    def event_date(self) -> int | None:
        """Когда случился сам апдейт: у правки — время правки."""
        return self._time("edit_date") or self.date

    def _time(self, key: str) -> int | None:
        value = self.payload.get(key)
        return value if isinstance(value, int) else None
