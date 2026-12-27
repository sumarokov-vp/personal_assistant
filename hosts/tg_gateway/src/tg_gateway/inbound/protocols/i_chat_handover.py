from collections.abc import Callable
from typing import Protocol

from tg_gateway.handover.handover_outcome import HandoverOutcome
from tg_gateway.updates.telegram_update import TelegramUpdate


class IChatHandover(Protocol):
    def covers(self, chat_id: int) -> bool: ...

    def accept(
        self,
        bot: str,
        chat_id: int,
        update: TelegramUpdate,
        publish: Callable[[], None],
    ) -> HandoverOutcome:
        """Решить судьбу апдейта и, если пора, вызвать publish."""
        ...
