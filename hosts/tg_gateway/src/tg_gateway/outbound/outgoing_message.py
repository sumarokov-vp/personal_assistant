import json
import re
from collections.abc import Collection
from dataclasses import dataclass, replace
from typing import Any

# Номера сообщений у обычной группы свои у каждого бота; у супергрупп и каналов — общие
SUPERGROUP_MAX_ID = -1000000000000


class OutgoingMessageError(Exception):
    """Сообщение tg.out не разобрать — повтор не поможет."""


@dataclass(frozen=True)
class OutgoingMessage:
    """Сообщение tg.out: `{bot, chat_id, text, reply_to_message_id?, reply_to_bot?}`.

    reply_to_bot — бот, в чьей нумерации дан reply_to_message_id; нет — это bot.
    """

    bot: str
    chat_id: int
    text: str
    reply_to_message_id: int | None = None
    reply_to_bot: str | None = None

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
        if isinstance(chat_id, bool) or not isinstance(chat_id, int):
            raise OutgoingMessageError("нет chat_id (числа)")
        if not isinstance(text, str) or not text:
            raise OutgoingMessageError("нет text")
        reply_to = raw.get("reply_to_message_id")
        if reply_to is not None and (
            isinstance(reply_to, bool) or not isinstance(reply_to, int)
        ):
            raise OutgoingMessageError("reply_to_message_id — не число")
        reply_to_bot = raw.get("reply_to_bot")
        if reply_to_bot is not None and not isinstance(reply_to_bot, str):
            raise OutgoingMessageError("reply_to_bot — не строка")
        return cls(
            bot=bot,
            chat_id=chat_id,
            text=text,
            reply_to_message_id=reply_to,
            reply_to_bot=reply_to_bot or None,
        )

    def readdressed(self, bots: Collection[str], active: str) -> "OutgoingMessage":
        """Упоминания других наших ботов чата — на действующего."""
        others = [re.escape(bot) for bot in bots if bot != active]
        if not others:
            return self
        pattern = rf"(?<!\w)@(?:{'|'.join(others)})(?!\w)"
        text = re.sub(pattern, f"@{active}", self.text, flags=re.IGNORECASE)
        return replace(self, text=text)

    def quote_known_to(self, sender: str) -> bool:
        """Верен ли номер цитируемого сообщения для бота, который отправляет."""
        return (
            self.chat_id <= SUPERGROUP_MAX_ID
            or (self.reply_to_bot or self.bot) == sender
        )

    def without_quote(self) -> "OutgoingMessage":
        return replace(self, reply_to_message_id=None)

    def send_params(self) -> dict[str, Any]:
        params: dict[str, Any] = {"chat_id": self.chat_id, "text": self.text}
        if self.reply_to_message_id is not None:
            # Исходное сообщение удалили — отправить всё равно, без цитаты
            params["reply_parameters"] = {
                "message_id": self.reply_to_message_id,
                "allow_sending_without_reply": True,
            }
        return params
