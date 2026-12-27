from dataclasses import dataclass


@dataclass(frozen=True)
class ChatSettings:
    """Чат шлюза: какие учётки брокера в него пишут и какие боты в нём стоят.

    Порядок bots — старшинство: первый — прежний бот, последний — преемник.
    """

    chat_id: int
    accounts: tuple[str, ...]
    bots: tuple[str, ...]
