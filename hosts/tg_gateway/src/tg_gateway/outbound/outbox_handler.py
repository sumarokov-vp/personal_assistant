import json
import logging
from collections.abc import Mapping
from datetime import UTC, datetime

from tg_gateway.outbound.outbox_decision import OutboxDecision
from tg_gateway.outbound.outgoing_message import OutgoingMessage, OutgoingMessageError
from tg_gateway.outbound.protocols.i_chat_senders import IChatSenders
from tg_gateway.outbound.protocols.i_failed_publisher import IFailedPublisher
from tg_gateway.outbound.protocols.i_message_sender import IMessageSender
from tg_gateway.retry_backoff import RetryBackoff
from tg_gateway.settings.chat_settings import ChatSettings
from tg_gateway.telegram.telegram_api_error import TelegramApiError
from tg_gateway.telegram.telegram_network_error import TelegramNetworkError

logger = logging.getLogger("tg_gateway")

TOO_MANY_REQUESTS = 429
FORBIDDEN = 403
BAD_REQUEST = 400
CLIENT_ERRORS = range(400, 500)
NOT_IN_CHAT_DESCRIPTIONS = ("chat not found", "not a member")


class OutboxHandler:
    """Одно сообщение tg.out → sendMessage → решение для брокера.

    - Пишет в чат только учётка из его accounts (account — user_id сообщения, его сверил брокер);
      чужая, без учётки, в чат не из chats — отказ forbidden, в Telegram ничего не уходит.
    - Шлёт действующий бот чата, что бы ни стояло в bot; его в чате нет — другой бот чата.
    - Telegram принял — ack.
    - Отказ без шансов (4xx кроме 429, кривое сообщение) — запись в tg.out.failed с ошибкой,
      после подтверждения брокера — ack. Не вышло записать — исключение, сообщение остаётся
      неподтверждённым и вернётся.
    - 429, 5xx, сеть — вернуть в очередь и выждать (retry_after у 429, иначе пауза с ростом).
    """

    def __init__(
        self,
        senders: Mapping[str, IMessageSender],
        chats: Mapping[int, ChatSettings],
        chat_senders: IChatSenders,
        failed: IFailedPublisher,
        backoff: RetryBackoff,
    ) -> None:
        self._senders = senders
        self._chats = chats
        self._chat_senders = chat_senders
        self._failed = failed
        self._backoff = backoff

    def handle(self, body: bytes, account: str | None) -> OutboxDecision:
        try:
            message = OutgoingMessage.parse(body)
        except OutgoingMessageError as error:
            return self._fail(
                self._original(body), {"kind": "bad_message", "description": str(error)}
            )
        refusal = self._refusal(message, account)
        if refusal is not None:
            return self._forbid(message, account, refusal)
        bots = self._chat_senders.senders(message.chat_id)
        message = message.readdressed(bots, active=bots[0])
        not_in_chat: list[TelegramApiError] = []
        for bot in bots:
            try:
                return self._send(bot, message)
            except TelegramApiError as error:
                if error.status == TOO_MANY_REQUESTS:
                    delay = error.retry_after or self._backoff.next_delay()
                    logger.warning(
                        "%s → %s: 429, повтор через %.0f с", bot, message.chat_id, delay
                    )
                    return OutboxDecision.requeue(delay)
                if self._is_not_in_chat(error):
                    logger.warning("%s → %s: %s", bot, message.chat_id, error)
                    not_in_chat.append(error)
                    continue
                if error.status in CLIENT_ERRORS:
                    return self._fail_by_telegram(body, error)
                return self._retry(bot, message, str(error))
            except TelegramNetworkError as error:
                return self._retry(bot, message, str(error))
        # Ни одного бота в чате нет — в отказ идёт ответ действующему
        return self._fail_by_telegram(body, not_in_chat[0])

    def _refusal(self, message: OutgoingMessage, account: str | None) -> str | None:
        chat = self._chats.get(message.chat_id)
        if not account:
            return "у сообщения нет user_id — учётка не известна"
        if chat is None:
            return f"чата {message.chat_id} нет в chats шлюза"
        if account not in chat.accounts:
            return f"учётке {account} писать в чат {message.chat_id} нельзя"
        if message.bot not in chat.bots:
            return f"бота {message.bot} нет в bots чата {message.chat_id}"
        return None

    def _send(self, bot: str, message: OutgoingMessage) -> OutboxDecision:
        if message.reply_to_message_id is not None and not message.quote_known_to(bot):
            logger.warning(
                "%s → %s: номер цитаты чужой нумерации (%s) — отправляю без цитаты",
                bot,
                message.chat_id,
                message.reply_to_bot or message.bot,
            )
            message = message.without_quote()
        sent = self._senders[bot].send_message(message.send_params())
        self._backoff.reset()
        logger.info(
            "%s → %s: отправлено, message_id %s",
            bot,
            message.chat_id,
            sent.get("message_id"),
        )
        return OutboxDecision.acknowledge()

    @staticmethod
    def _is_not_in_chat(error: TelegramApiError) -> bool:
        description = error.description.casefold()
        return error.status == FORBIDDEN or (
            error.status == BAD_REQUEST
            and any(phrase in description for phrase in NOT_IN_CHAT_DESCRIPTIONS)
        )

    def _retry(self, bot: str, message: OutgoingMessage, reason: str) -> OutboxDecision:
        delay = self._backoff.next_delay()
        logger.warning(
            "%s → %s: %s — повтор через %.0f с",
            bot,
            message.chat_id,
            reason,
            delay,
        )
        return OutboxDecision.requeue(delay)

    def _forbid(
        self, message: OutgoingMessage, account: str | None, reason: str
    ) -> OutboxDecision:
        # Текста в отказе нет: он пришёл от того, кому сюда писать нельзя
        original = {
            "bot": message.bot,
            "chat_id": message.chat_id,
            "reply_to_message_id": message.reply_to_message_id,
            "reply_to_bot": message.reply_to_bot,
        }
        return self._fail(
            original, {"kind": "forbidden", "account": account, "description": reason}
        )

    def _fail_by_telegram(self, body: bytes, error: TelegramApiError) -> OutboxDecision:
        return self._fail(
            self._original(body),
            {
                "kind": "telegram",
                "status": error.status,
                "description": error.description,
            },
        )

    @staticmethod
    def _original(body: bytes) -> object:
        try:
            return json.loads(body)
        except ValueError:
            return body.decode(errors="replace")

    def _fail(self, original: object, error: dict[str, object]) -> OutboxDecision:
        record = {
            "message": original,
            "error": error,
            "failed_at": datetime.now(UTC).isoformat(timespec="seconds"),
        }
        self._failed.publish(json.dumps(record, ensure_ascii=False).encode())
        logger.error("tg.out → tg.out.failed: %s", error)
        return OutboxDecision.acknowledge()
