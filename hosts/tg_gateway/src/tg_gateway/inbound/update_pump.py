import json
import logging

from tg_gateway.inbound.protocols.i_offset_store import IOffsetStore
from tg_gateway.inbound.protocols.i_update_publisher import IUpdatePublisher
from tg_gateway.inbound.protocols.i_updates_source import IUpdatesSource
from tg_gateway.inbound.update_routing import UpdateRouting

logger = logging.getLogger("tg_gateway")


class UpdatePump:
    """Один цикл входящих бота: getUpdates → публикация каждого апдейта с подтверждением → offset.

    Offset сохраняется только после того, как брокер подтвердил ВСЕ апдейты пачки. Упала
    публикация — исключение наверх, offset не сдвинут: Telegram отдаст ту же пачку снова
    (возможен повтор уже опубликованных — получатель различает по update_id).
    """

    def __init__(
        self,
        bot: str,
        source: IUpdatesSource,
        publisher: IUpdatePublisher,
        offsets: IOffsetStore,
        routing: UpdateRouting,
        poll_seconds: int,
    ) -> None:
        self._bot = bot
        self._source = source
        self._publisher = publisher
        self._offsets = offsets
        self._routing = routing
        self._poll_seconds = poll_seconds

    def pump_once(self) -> int:
        updates = self._source.get_updates(self._offsets.load(), self._poll_seconds)
        if not updates:
            return 0
        for update in updates:
            key = self._routing.routing_key(self._bot, update)
            self._publisher.publish(
                key, json.dumps(update, ensure_ascii=False).encode()
            )
            logger.info("%s: update %s → %s", self._bot, update.get("update_id"), key)
        self._offsets.save(max(int(update["update_id"]) for update in updates) + 1)
        return len(updates)
