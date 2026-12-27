from dataclasses import dataclass, field


@dataclass
class SeenMessage:
    """Одно сообщение чата глазами всех ботов: сколько раз опубликовано и какие update_id видели.

    Два одинаковых сообщения в одну секунду дают один отпечаток — их различает порядковый номер
    апдейта у бота: n-й публикуется, только если опубликовано меньше n.
    """

    at: int
    published: int = 0
    updates: dict[str, list[int]] = field(default_factory=dict)

    def ordinal(self, bot: str, update_id: int) -> int:
        seen = self.updates.get(bot, [])
        return seen.index(update_id) + 1 if update_id in seen else len(seen) + 1

    def note(self, bot: str, update_id: int) -> None:
        seen = self.updates.setdefault(bot, [])
        if update_id not in seen:
            seen.append(update_id)
