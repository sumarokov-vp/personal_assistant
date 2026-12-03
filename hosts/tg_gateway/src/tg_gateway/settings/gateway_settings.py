from dataclasses import dataclass

from tg_gateway.settings.amqp_settings import AmqpSettings
from tg_gateway.settings.bot_settings import BotSettings


@dataclass(frozen=True)
class GatewaySettings:
    bots: tuple[BotSettings, ...]
    amqp: AmqpSettings
