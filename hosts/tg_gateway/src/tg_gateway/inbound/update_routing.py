from typing import Any

# Апдейты без чата (inline_query, poll и т. п.) уходят с этим ключом и, не найдя привязки,
# ложатся в tg.unrouted через alternate exchange — не теряются.
NO_CHAT = "none"


class UpdateRouting:
    """Ключ маршрута апдейта: `<бот>.<chat_id>`; chat_id — из того объекта апдейта, где есть chat."""

    def routing_key(self, bot: str, update: dict[str, Any]) -> str:
        return f"{bot}.{self._chat_id(update)}"

    @staticmethod
    def _chat_id(update: dict[str, Any]) -> str:
        for key, value in update.items():
            if key == "update_id" or not isinstance(value, dict):
                continue
            chat = value.get("chat")
            if chat is None and isinstance(value.get("message"), dict):
                chat = value["message"].get("chat")  # callback_query
            if isinstance(chat, dict) and chat.get("id") is not None:
                return str(chat["id"])
        return NO_CHAT
