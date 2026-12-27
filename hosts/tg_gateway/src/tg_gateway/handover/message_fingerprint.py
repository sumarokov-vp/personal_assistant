import hashlib
import json
from collections.abc import Iterator
from typing import Any

from tg_gateway.updates.telegram_update import TelegramUpdate

# Вложенные чужие сообщения: разные боты могут видеть их по-разному
NESTED_MESSAGES = frozenset({"reply_to_message", "external_reply", "pinned_message"})


def message_fingerprint(update: TelegramUpdate) -> str:
    """Отпечаток сообщения, одинаковый у всех ботов чата: message_id у каждого из них свой."""
    payload = update.payload
    sender = payload.get("from") or payload.get("sender_chat") or {}
    parts = [
        update.kind,
        sender.get("id"),
        payload.get("date"),
        payload.get("edit_date"),
        payload.get("text"),
        payload.get("caption"),
        sorted(set(_file_ids(payload))),
        (payload.get("poll") or {}).get("id"),
        [member.get("id") for member in payload.get("new_chat_members") or []],
        (payload.get("left_chat_member") or {}).get("id"),
        payload.get(
            "id"
        ),  # callback_query: нажатие видит только бот, приславший кнопку
    ]
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()


def _file_ids(value: Any) -> Iterator[str]:
    if isinstance(value, dict):
        for key, item in value.items():
            if key == "file_unique_id":
                yield str(item)
            elif key not in NESTED_MESSAGES:
                yield from _file_ids(item)
    elif isinstance(value, list):
        for item in value:
            yield from _file_ids(item)
