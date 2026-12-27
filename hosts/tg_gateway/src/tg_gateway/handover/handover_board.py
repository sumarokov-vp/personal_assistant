import threading
import time
from collections.abc import Callable, Mapping, Sequence

from tg_gateway.handover.chat_handover import ChatHandover
from tg_gateway.handover.chat_state_store import ChatStateStore
from tg_gateway.handover.handover_outcome import HandoverOutcome
from tg_gateway.handover.protocols.i_bot_rights import IBotRights
from tg_gateway.settings.chat_settings import ChatSettings
from tg_gateway.updates.telegram_update import TelegramUpdate


class HandoverBoard:
    """Передача чатов, общая для потоков всех ботов и потока исходящих.

    Замок держится от решения до записи, вместе с публикацией: иначе два бота, получив одно
    сообщение одновременно, оба увидели бы «ещё не публиковали».
    """

    def __init__(
        self,
        chats: Sequence[ChatSettings],
        store: ChatStateStore,
        rights: Mapping[str, IBotRights],
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._lock = threading.Lock()
        self._store = store
        self._bots = {chat.chat_id: chat.bots for chat in chats}
        self._chats = {
            chat.chat_id: ChatHandover(chat, store.load(chat.chat_id), rights, clock)
            for chat in chats
        }

    def covers(self, chat_id: int) -> bool:
        return chat_id in self._chats

    def accept(
        self,
        bot: str,
        chat_id: int,
        update: TelegramUpdate,
        publish: Callable[[], None],
    ) -> HandoverOutcome:
        if bot not in self._bots[chat_id]:
            return HandoverOutcome.FOREIGN_BOT
        with self._lock:
            chat = self._chats[chat_id]
            outcome = chat.decide(bot, update)
            if outcome is HandoverOutcome.PUBLISHED:
                publish()
            chat.record(bot, update, outcome)
            self._store.save(chat_id, chat.state)
            return outcome

    def senders(self, chat_id: int) -> list[str]:
        with self._lock:
            return self._chats[chat_id].senders()
