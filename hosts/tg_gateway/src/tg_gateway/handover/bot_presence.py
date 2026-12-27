from dataclasses import dataclass

GONE_STATUSES = frozenset({"left", "kicked"})
ADMIN_STATUSES = frozenset({"administrator", "creator"})


@dataclass(frozen=True)
class BotPresence:
    """Последнее известное о боте в чате: статус Telegram и когда он стал таким.

    update_id — 0, если об уходе бота сообщил другой бот: их номера несравнимы.
    """

    status: str
    date: int
    update_id: int = 0

    @property
    def present(self) -> bool:
        return self.status not in GONE_STATUSES

    def newer_than(self, other: "BotPresence | None") -> bool:
        """Повторно выданный Telegram старый апдейт не должен откатить более позднее знание."""
        return other is None or (self.date, self.update_id) > (
            other.date,
            other.update_id,
        )
