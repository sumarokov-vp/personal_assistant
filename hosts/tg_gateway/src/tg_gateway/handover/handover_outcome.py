from enum import Enum


class HandoverOutcome(Enum):
    """Что передача решила про апдейт; значение — текст для лога."""

    PUBLISHED = "опубликован"
    DUPLICATE = "уже опубликован — пропущен"
    NOT_ACTIVE = "бот в чате не действующий — отброшен"
    FOREIGN_BOT = "бота нет в bots чата — отброшен"
    MEMBERSHIP = "учтён, в очередь не идёт"
