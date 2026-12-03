import json
from dataclasses import dataclass
from typing import Any


class OutgoingMessageError(Exception):
    """Сообщение tg.out не разобрать — повтор не поможет."""


@dataclass(frozen=True)
class OutgoingMessage:
    """Сообщение tg.out: `{bot, chat_id, text, reply_to_message_id?}`."""

    bot: str
    chat_id: int | str
    text: str
    reply_to_message_id: int | None = None

    @classmethod
    def parse(cls, body: bytes) -> "OutgoingMessage":
        try:
            raw = json.loads(body)
        except ValueError as error:
            raise OutgoingMessageError("тело не JSON") from error
        if not isinstance(raw, dict):
            raise OutgoingMessageError("тело — не объект")
        bot, chat_id, text = raw.get("bot"), raw.get("chat_id"), raw.get("text")
        if not isinstance(bot, str) or not bot:
            raise OutgoingMessageError("нет bot")
        if (
            isinstance(chat_id, bool)
            or not isinstance(chat_id, int | str)
            or chat_id == ""
        ):
            raise OutgoingMessageError("нет chat_id")
        if not isinstance(text, str) or not text:
            raise OutgoingMessageError("нет text")
        reply_to = raw.get("reply_to_message_id")
        if reply_to is not None and (
            isinstance(reply_to, bool) or not isinstance(reply_to, int)
        ):
            raise OutgoingMessageError("reply_to_message_id — не число")
        return cls(bot=bot, chat_id=chat_id, text=text, reply_to_message_id=reply_to)

    def send_params(self) -> dict[str, Any]:
        params: dict[str, Any] = {"chat_id": self.chat_id, "text": self.text}
        if self.reply_to_message_id is not None:
            # Исходное сообщение удалили — отправить всё равно, без цитаты
            params["reply_parameters"] = {
                "message_id": self.reply_to_message_id,
                "allow_sending_without_reply": True,
            }
        return params
