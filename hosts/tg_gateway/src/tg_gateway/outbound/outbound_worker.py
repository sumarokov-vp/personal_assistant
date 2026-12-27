import logging
import threading
from collections.abc import Mapping

from tg_gateway.amqp.confirmed_publisher import ConfirmedPublisher
from tg_gateway.amqp.connection_factory import ConnectionFactory
from tg_gateway.outbound.exchange_failed_publisher import ExchangeFailedPublisher
from tg_gateway.outbound.outbox_handler import OutboxHandler
from tg_gateway.outbound.protocols.i_chat_senders import IChatSenders
from tg_gateway.outbound.protocols.i_message_sender import IMessageSender
from tg_gateway.retry_backoff import RetryBackoff
from tg_gateway.settings.chat_settings import ChatSettings

logger = logging.getLogger("tg_gateway")

INACTIVITY_SECONDS = 1.0


class OutboundWorker:
    """Поток исходящих: своё соединение, потребитель tg.out по одному сообщению (prefetch 1).

    Пауза перед повтором — connection.sleep: heartbeat брокеру идёт и во время ожидания.
    Обрыв — сообщение без ack вернётся в очередь само; переподключение с паузой.
    """

    def __init__(
        self,
        senders: Mapping[str, IMessageSender],
        chats: Mapping[int, ChatSettings],
        chat_senders: IChatSenders,
        connections: ConnectionFactory,
        queue: str,
        failed_exchange: str,
        stop: threading.Event,
    ) -> None:
        self._senders = senders
        self._chats = chats
        self._chat_senders = chat_senders
        self._connections = connections
        self._queue = queue
        self._failed_exchange = failed_exchange
        self._stop = stop
        self._backoff = RetryBackoff()

    def run(self) -> None:
        reconnect = RetryBackoff()
        while not self._stop.is_set():
            try:
                self._session(reconnect)
            except Exception as error:  # noqa: BLE001 — любой сбой: переподключиться, без ack сообщение вернётся
                delay = reconnect.next_delay()
                logger.error(
                    "исходящие: %s: %s — пауза %.0f с",
                    type(error).__name__,
                    error,
                    delay,
                )
                self._stop.wait(delay)

    def _session(self, reconnect: RetryBackoff) -> None:
        connection = self._connections.connect()
        try:
            consume_channel = connection.channel()
            consume_channel.basic_qos(prefetch_count=1)
            failed = ExchangeFailedPublisher(
                ConfirmedPublisher(connection.channel()), self._failed_exchange
            )
            handler = OutboxHandler(
                self._senders, self._chats, self._chat_senders, failed, self._backoff
            )
            logger.info("исходящие: потребитель %s запущен", self._queue)
            reconnect.reset()
            for method, properties, body in consume_channel.consume(
                self._queue, inactivity_timeout=INACTIVITY_SECONDS
            ):
                if self._stop.is_set():
                    break
                if method is None or method.delivery_tag is None:
                    continue
                # user_id сверяет с логином сам брокер — подделать учётку нельзя
                account = properties.user_id if properties else None
                decision = handler.handle(
                    body or b"", str(account) if account else None
                )
                if decision.ack:
                    consume_channel.basic_ack(method.delivery_tag)
                else:
                    consume_channel.basic_nack(method.delivery_tag, requeue=True)
                    connection.sleep(decision.delay_seconds)
        finally:
            if connection.is_open:
                connection.close()
