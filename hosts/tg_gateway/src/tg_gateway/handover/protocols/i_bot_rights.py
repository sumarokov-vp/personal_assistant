from typing import Protocol


class IBotRights(Protocol):
    def can_read_all_messages(self) -> bool: ...

    def status_in(self, chat_id: int) -> str | None: ...
