from dataclasses import dataclass


@dataclass(frozen=True)
class BotSettings:
    """Бот шлюза: username (ключ маршрута, поле `bot` в tg.out) и путь к токену в pass."""

    name: str
    token_pass_entry: str
