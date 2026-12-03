import json
import logging
from collections.abc import Mapping
from datetime import UTC, datetime

from tg_gateway.outbound.outbox_decision import OutboxDecision
from tg_gateway.outbound.outgoing_message import OutgoingMessage, OutgoingMessageError
from tg_gateway.outbound.protocols.i_failed_publisher import IFailedPublisher
from tg_gateway.outbound.protocols.i_message_sender import IMessageSender
from tg_gateway.retry_backoff import RetryBackoff
from tg_gateway.telegram.telegram_api_error import TelegramApiError
from tg_gateway.telegram.telegram_network_error import TelegramNetworkError

logger = logging.getLogger("tg_gateway")

TOO_MANY_REQUESTS = 429
CLIENT_ERRORS = range(400, 500)


class OutboxHandler:
    """Одно сообщение tg.out → sendMessage → решение для брокера.

    - Telegram принял — ack.
    - Отказ без шансов (4xx кроме 429, кривое сообщение, неизвестный бот) — запись в tg.out.failed
      с ошибкой, после подтверждения брокера — ack. Не вышло записать — исключение, сообщение
      остаётся неподтверждённым и вернётся.
    - 429, 5xx, сеть — вернуть в очередь и выждать (retry_after у 429, иначе пауза с ростом).
    """

    def __init__(
        self,
        senders: Mapping[str, IMessageSender],
        failed: IFailedPublisher,
        backoff: RetryBackoff,
    ) -> None:
        self._senders = senders
        self._failed = failed
        self._backoff = backoff

    def handle(self, body: bytes) -> OutboxDecision:
        try:
            message = OutgoingMessage.parse(body)
        except OutgoingMessageError as error:
            return self._fail(body, {"kind": "bad_message", "description": str(error)})
        sender = self._senders.get(message.bot)
        if sender is None:
            return self._fail(
                body,
                {
                    "kind": "unknown_bot",
                    "description": f"бота {message.bot} у шлюза нет",
                },
            )
        try:
            sent = sender.send_message(message.send_params())
        except TelegramApiError as error:
            if error.status == TOO_MANY_REQUESTS:
                delay = error.retry_after or self._backoff.next_delay()
                logger.warning(
                    "%s → %s: 429, повтор через %.0f с",
                    message.bot,
                    message.chat_id,
                    delay,
                )
                return OutboxDecision.requeue(delay)
            if error.status in CLIENT_ERRORS:
                return self._fail(
                    body,
                    {
                        "kind": "telegram",
                        "status": error.status,
                        "description": error.description,
                    },
                )
            return self._retry(message, str(error))
        except TelegramNetworkError as error:
            return self._retry(message, str(error))
        self._backoff.reset()
        logger.info(
            "%s → %s: отправлено, message_id %s",
            message.bot,
            message.chat_id,
            sent.get("message_id"),
        )
        return OutboxDecision.acknowledge()

    def _retry(self, message: OutgoingMessage, reason: str) -> OutboxDecision:
        delay = self._backoff.next_delay()
        logger.warning(
            "%s → %s: %s — повтор через %.0f с",
            message.bot,
            message.chat_id,
            reason,
            delay,
        )
        return OutboxDecision.requeue(delay)

    def _fail(self, body: bytes, error: dict[str, object]) -> OutboxDecision:
        try:
            original: object = json.loads(body)
        except ValueError:
            original = body.decode(errors="replace")
        record = {
            "message": original,
            "error": error,
            "failed_at": datetime.now(UTC).isoformat(timespec="seconds"),
        }
        self._failed.publish(json.dumps(record, ensure_ascii=False).encode())
        logger.error("tg.out → tg.out.failed: %s", error)
        return OutboxDecision.acknowledge()
