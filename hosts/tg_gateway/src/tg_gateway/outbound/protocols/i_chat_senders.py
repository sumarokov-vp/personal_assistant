from typing import Protocol


class IChatSenders(Protocol):
    def senders(self, chat_id: int) -> list[str]:
        """Боты чата: первый — действующий, дальше запасные."""
        ...
