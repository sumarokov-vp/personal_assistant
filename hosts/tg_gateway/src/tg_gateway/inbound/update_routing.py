from tg_gateway.updates.telegram_update import TelegramUpdate

# Апдейты без чата (inline_query, poll и т. п.) уходят с этим ключом и, не найдя привязки,
# ложатся в tg.unrouted через alternate exchange — не теряются.
NO_CHAT = "none"


class UpdateRouting:
    """Ключ маршрута апдейта: `<бот>.<chat_id>`; chat_id — из того объекта апдейта, где есть chat."""

    def routing_key(self, bot: str, update: TelegramUpdate) -> str:
        chat_id = update.chat_id
        return f"{bot}.{NO_CHAT if chat_id is None else chat_id}"
