from dataclasses import asdict, dataclass, field
from typing import Any

from tg_gateway.handover.bot_presence import BotPresence
from tg_gateway.handover.seen_message import SeenMessage


@dataclass
class ChatState:
    """Состояние передачи одного чата. Текстов сообщений здесь нет — только их отпечатки.

    since — момент последнего перехода (время Telegram); blind — боты, вошедшие в чат с
    включённым privacy mode: он снимается только повторным добавлением бота.
    """

    active: str
    since: int = 0
    presence: dict[str, BotPresence] = field(default_factory=dict)
    blind: set[str] = field(default_factory=set)
    messages: dict[str, SeenMessage] = field(default_factory=dict)

    def to_json(self) -> dict[str, Any]:
        return {**asdict(self), "blind": sorted(self.blind)}

    @classmethod
    def from_json(cls, raw: dict[str, Any]) -> "ChatState":
        return cls(
            active=str(raw["active"]),
            since=int(raw["since"]),
            presence={
                bot: BotPresence(**item) for bot, item in raw["presence"].items()
            },
            blind=set(raw["blind"]),
            messages={
                key: SeenMessage(**item) for key, item in raw["messages"].items()
            },
        )
