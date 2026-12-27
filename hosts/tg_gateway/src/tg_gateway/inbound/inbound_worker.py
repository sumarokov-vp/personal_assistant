import logging
import threading
from pathlib import Path

from tg_gateway.amqp.confirmed_publisher import ConfirmedPublisher
from tg_gateway.amqp.connection_factory import ConnectionFactory
from tg_gateway.inbound.exchange_update_publisher import ExchangeUpdatePublisher
from tg_gateway.inbound.offset_store import OffsetStore
from tg_gateway.inbound.protocols.i_chat_handover import IChatHandover
from tg_gateway.inbound.update_pump import UpdatePump
from tg_gateway.inbound.update_routing import UpdateRouting
from tg_gateway.retry_backoff import RetryBackoff
from tg_gateway.telegram.telegram_api_error import TelegramApiError
from tg_gateway.telegram.telegram_bot_api import TelegramBotApi

logger = logging.getLogger("tg_gateway")

LONG_POLL_SECONDS = 25


class InboundWorker:
    """Поток входящих одного бота: своё соединение с брокером, цикл UpdatePump.

    Сбой брокера или Telegram — лог, пауза с ростом, новое соединение; offset при этом не
    двигался. Данные не теряются ни при сбое, ни при падении процесса (его поднимет launchd).
    """

    def __init__(
        self,
        bot: str,
        api: TelegramBotApi,
        connections: ConnectionFactory,
        exchange: str,
        offset_file: Path,
        initial_offset_file: Path | None,
        handover: IChatHandover,
        publish_private: bool,
        stop: threading.Event,
    ) -> None:
        self._bot = bot
        self._api = api
        self._connections = connections
        self._exchange = exchange
        self._offsets = OffsetStore(offset_file, initial_offset_file)
        self._handover = handover
        self._publish_private = publish_private
        self._stop = stop
        self._backoff = RetryBackoff()

    def run(self) -> None:
        while not self._stop.is_set():
            try:
                self._session()
            except TelegramApiError as error:
                # 409 — бота читает кто-то ещё (agent-chat-poll не остановлен); 401 — токен
                delay = error.retry_after or self._backoff.next_delay()
                logger.error("%s: %s — пауза %.0f с", self._bot, error, delay)
                self._stop.wait(delay)
            except Exception as error:  # noqa: BLE001 — любой сбой: переподключиться, offset цел
                delay = self._backoff.next_delay()
                logger.error(
                    "%s: входящие: %s: %s — пауза %.0f с",
                    self._bot,
                    type(error).__name__,
                    error,
                    delay,
                )
                self._stop.wait(delay)

    def _session(self) -> None:
        connection = self._connections.connect()
        try:
            channel = connection.channel()
            pump = UpdatePump(
                bot=self._bot,
                source=self._api,
                publisher=ExchangeUpdatePublisher(
                    ConfirmedPublisher(channel), self._exchange
                ),
                offsets=self._offsets,
                routing=UpdateRouting(),
                handover=self._handover,
                publish_private=self._publish_private,
                poll_seconds=LONG_POLL_SECONDS,
            )
            logger.info("%s: входящие — соединение с брокером открыто", self._bot)
            while not self._stop.is_set():
                pump.pump_once()
                self._backoff.reset()
                connection.process_data_events(time_limit=0)  # heartbeat между опросами
        finally:
            if connection.is_open:
                connection.close()
