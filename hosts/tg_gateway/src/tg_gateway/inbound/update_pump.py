import json
import logging
from typing import Any

from tg_gateway.inbound.protocols.i_chat_handover import IChatHandover
from tg_gateway.inbound.protocols.i_offset_store import IOffsetStore
from tg_gateway.inbound.protocols.i_update_publisher import IUpdatePublisher
from tg_gateway.inbound.protocols.i_updates_source import IUpdatesSource
from tg_gateway.inbound.update_routing import UpdateRouting
from tg_gateway.updates.telegram_update import TelegramUpdate

logger = logging.getLogger("tg_gateway")


class UpdatePump:
    """Один цикл входящих бота: getUpdates → публикация каждого апдейта с подтверждением → offset.

    Offset сохраняется только после того, как брокер подтвердил ВСЕ апдейты пачки. Упала
    публикация — исключение наверх, offset не сдвинут: Telegram отдаст ту же пачку снова
    (возможен повтор уже опубликованных — получатель различает по update_id).

    Публикуется не всё: личка и апдейты без чата — только при publish_private, а в чатах, за
    которыми следит передача (handover), решает она.
    """

    def __init__(
        self,
        bot: str,
        source: IUpdatesSource,
        publisher: IUpdatePublisher,
        offsets: IOffsetStore,
        routing: UpdateRouting,
        handover: IChatHandover,
        publish_private: bool,
        poll_seconds: int,
    ) -> None:
        self._bot = bot
        self._source = source
        self._publisher = publisher
        self._offsets = offsets
        self._routing = routing
        self._handover = handover
        self._publish_private = publish_private
        self._poll_seconds = poll_seconds

    def pump_once(self) -> int:
        updates = self._source.get_updates(self._offsets.load(), self._poll_seconds)
        if not updates:
            return 0
        for update in updates:
            self._handle(update)
        self._offsets.save(max(int(update["update_id"]) for update in updates) + 1)
        return len(updates)

    def _handle(self, raw: dict[str, Any]) -> None:
        update = TelegramUpdate.parse(raw)
        key = self._routing.routing_key(self._bot, update)

        def publish() -> None:
            self._publisher.publish(key, json.dumps(raw, ensure_ascii=False).encode())

        chat_id = update.chat_id
        if chat_id is None or update.is_private:
            # В логе — ни id, ни ключа: у лички chat_id и есть id человека
            if self._publish_private:
                publish()
                logger.info("%s: %s вне групп — опубликован", self._bot, update.kind)
            else:
                logger.info("%s: %s вне групп — отброшен", self._bot, update.kind)
            return
        if not self._handover.covers(chat_id):
            publish()
            logger.info("%s: update %s → %s", self._bot, update.update_id, key)
            return
        outcome = self._handover.accept(self._bot, chat_id, update, publish)
        logger.info(
            "%s: update %s (%s) → %s: %s",
            self._bot,
            update.update_id,
            update.kind,
            key,
            outcome.value,
        )
