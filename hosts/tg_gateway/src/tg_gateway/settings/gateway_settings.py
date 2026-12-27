from dataclasses import dataclass

from tg_gateway.settings.amqp_settings import AmqpSettings
from tg_gateway.settings.bot_settings import BotSettings
from tg_gateway.settings.chat_settings import ChatSettings


@dataclass(frozen=True)
class GatewaySettings:
    bots: tuple[BotSettings, ...]
    chats: tuple[ChatSettings, ...]
    publish_private_chats: bool
    amqp: AmqpSettings
