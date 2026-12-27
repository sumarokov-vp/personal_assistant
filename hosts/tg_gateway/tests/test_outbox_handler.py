import json
import logging
from typing import Any

import pytest

from tg_gateway.outbound.outbox_handler import OutboxHandler
from tg_gateway.retry_backoff import RetryBackoff
from tg_gateway.settings.chat_settings import ChatSettings
from tg_gateway.telegram.telegram_api_error import TelegramApiError
from tg_gateway.telegram.telegram_network_error import TelegramNetworkError

BOT = "most_a_sumarokov_bot"
SUCCESSOR = "sumarokov_personal_assistant_bot"
GROUP = -5522484542
SUPERGROUP = -1005907955188
ACCOUNT = "tg-most"
CHATS = {
    chat_id: ChatSettings(chat_id, (ACCOUNT,), (BOT, SUCCESSOR))
    for chat_id in (GROUP, SUPERGROUP)
}


class FakeSender:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.sent: list[dict[str, Any]] = []

    def send_message(self, params: dict[str, Any]) -> dict[str, Any]:
        if self.error is not None:
            raise self.error
        self.sent.append(params)
        return {"message_id": 99}


class FakeFailed:
    def __init__(self) -> None:
        self.records: list[dict[str, Any]] = []

    def publish(self, body: bytes) -> None:
        self.records.append(json.loads(body))


class BrokerDownError(Exception):
    pass


class BrokenFailed:
    def publish(self, body: bytes) -> None:
        raise BrokerDownError


def body(**fields: Any) -> bytes:
    return json.dumps(
        {"bot": BOT, "chat_id": GROUP, "text": "привет", **fields}
    ).encode()


class FakeChatSenders:
    def __init__(self, *bots: str) -> None:
        self.bots = list(bots)

    def senders(self, chat_id: int) -> list[str]:
        return self.bots


def handler(
    sender: FakeSender,
    failed: Any,
    successor: FakeSender | None = None,
    active: str = BOT,
) -> OutboxHandler:
    """successor не задан — в чате один прежний бот."""
    senders = (
        {BOT: sender} if successor is None else {BOT: sender, SUCCESSOR: successor}
    )
    order = sorted(senders, key=lambda bot: bot != active)
    return OutboxHandler(
        senders, CHATS, FakeChatSenders(*order), failed, RetryBackoff(first=3)
    )


def test_sent_message_acked():
    sender, failed = FakeSender(), FakeFailed()

    decision = handler(sender, failed).handle(body(reply_to_message_id=5), ACCOUNT)

    assert decision.ack
    assert sender.sent == [
        {
            "chat_id": GROUP,
            "text": "привет",
            "reply_parameters": {"message_id": 5, "allow_sending_without_reply": True},
        }
    ]
    assert failed.records == []


def test_telegram_400_goes_to_failed_and_acked():
    failed = FakeFailed()
    sender = FakeSender(TelegramApiError(400, "Bad Request: chat not found"))

    decision = handler(sender, failed).handle(body(), ACCOUNT)

    assert decision.ack
    assert len(failed.records) == 1
    record = failed.records[0]
    assert record["message"]["text"] == "привет"
    assert record["error"] == {
        "kind": "telegram",
        "status": 400,
        "description": "Bad Request: chat not found",
    }


def test_failed_not_recorded_means_no_ack():
    sender = FakeSender(TelegramApiError(403, "Forbidden: bot was kicked"))

    with pytest.raises(BrokerDownError):
        handler(sender, BrokenFailed()).handle(body(), ACCOUNT)


@pytest.mark.parametrize(
    "error",
    [
        TelegramApiError(502, "Bad Gateway"),
        TelegramApiError(500, ""),
        TelegramNetworkError("sendMessage: URLError"),
    ],
)
def test_server_or_network_error_requeued_without_ack(error: Exception):
    failed = FakeFailed()

    decision = handler(FakeSender(error), failed).handle(body(), ACCOUNT)

    assert not decision.ack
    assert decision.delay_seconds == 3
    assert failed.records == []


def test_429_requeued_after_retry_after():
    decision = handler(
        FakeSender(TelegramApiError(429, "Too Many Requests", retry_after=17)),
        FakeFailed(),
    ).handle(body(), ACCOUNT)

    assert not decision.ack
    assert decision.delay_seconds == 17


@pytest.mark.parametrize(
    "raw",
    [
        b"not json",
        json.dumps({"bot": BOT, "chat_id": 1}).encode(),
        json.dumps({"bot": BOT, "text": "x"}).encode(),
    ],
)
def test_malformed_message_goes_to_failed(raw: bytes):
    failed = FakeFailed()

    decision = handler(FakeSender(), failed).handle(raw, ACCOUNT)

    assert decision.ack
    assert failed.records[0]["error"]["kind"] == "bad_message"


@pytest.mark.parametrize(
    ("account", "fields"),
    [
        (None, {}),
        ("tg-lorsau", {}),
        (ACCOUNT, {"chat_id": -42}),
        (ACCOUNT, {"chat_id": 777000111}),  # личка владельца
        (ACCOUNT, {"bot": "other_bot"}),
    ],
)
def test_forbidden_not_sent_and_text_not_kept(
    account: str | None, fields: dict[str, Any], caplog: pytest.LogCaptureFixture
):
    caplog.set_level(logging.DEBUG)
    sender, failed = FakeSender(), FakeFailed()

    decision = handler(sender, failed).handle(body(**fields), account)

    assert decision.ack
    assert sender.sent == []
    assert failed.records[0]["error"]["kind"] == "forbidden"
    assert "привет" not in json.dumps(failed.records, ensure_ascii=False)
    assert "привет" not in caplog.text


def test_active_bot_sends_whatever_bot_is_asked():
    old, new = FakeSender(), FakeSender()

    handler(old, FakeFailed(), new, active=SUCCESSOR).handle(body(), ACCOUNT)

    assert old.sent == []
    assert new.sent == [{"chat_id": GROUP, "text": "привет"}]


@pytest.mark.parametrize(
    ("chat_id", "fields", "quoted"),
    [
        (GROUP, {}, False),  # номер — в нумерации bot, а он не действующий
        (GROUP, {"reply_to_bot": BOT}, False),
        (GROUP, {"reply_to_bot": SUCCESSOR}, True),
        (SUPERGROUP, {}, True),
        (SUPERGROUP, {"reply_to_bot": BOT}, True),
    ],
)
def test_quote_kept_only_when_number_is_valid_for_sender(
    chat_id: int, fields: dict[str, Any], quoted: bool
):
    new = FakeSender()

    handler(FakeSender(), FakeFailed(), new, active=SUCCESSOR).handle(
        body(chat_id=chat_id, reply_to_message_id=5, **fields), ACCOUNT
    )

    assert ("reply_parameters" in new.sent[0]) is quoted


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (f"@{BOT}, привет", f"@{SUCCESSOR}, привет"),
        (f"(@{BOT.upper()})", f"(@{SUCCESSOR})"),
        (f"@{BOT}2 и x@{BOT}", f"@{BOT}2 и x@{BOT}"),
        (f"{BOT} и @{SUCCESSOR}", f"{BOT} и @{SUCCESSOR}"),
    ],
)
def test_mention_of_other_own_bot_readdressed(text: str, expected: str):
    new = FakeSender()

    handler(FakeSender(), FakeFailed(), new, active=SUCCESSOR).handle(
        body(text=text), ACCOUNT
    )

    assert new.sent[0]["text"] == expected


@pytest.mark.parametrize(
    "error",
    [
        TelegramApiError(403, "Forbidden: bot was kicked from the group chat"),
        TelegramApiError(400, "Bad Request: chat not found"),
        TelegramApiError(400, "Bad Request: user is not a member of the chat"),
    ],
)
def test_sender_not_in_chat_replaced_by_other_bot(error: TelegramApiError):
    old, failed = FakeSender(), FakeFailed()

    decision = handler(old, failed, FakeSender(error), active=SUCCESSOR).handle(
        body(reply_to_message_id=5), ACCOUNT
    )

    assert decision.ack
    assert failed.records == []
    # Номер цитаты — в нумерации прежнего бота, а отправляет теперь он
    assert old.sent[0]["reply_parameters"]["message_id"] == 5


def test_nobody_in_chat_goes_to_failed_with_answer_to_active():
    failed = FakeFailed()

    decision = handler(
        FakeSender(TelegramApiError(400, "Bad Request: chat not found")),
        failed,
        FakeSender(TelegramApiError(403, "Forbidden: bot was kicked")),
        active=SUCCESSOR,
    ).handle(body(), ACCOUNT)

    assert decision.ack
    assert failed.records[0]["error"]["status"] == 403
    assert failed.records[0]["message"]["text"] == "привет"


def test_other_400_does_not_try_other_bot():
    old, failed = FakeSender(), FakeFailed()

    handler(
        old,
        failed,
        FakeSender(TelegramApiError(400, "Bad Request: message is too long")),
        active=SUCCESSOR,
    ).handle(body(), ACCOUNT)

    assert old.sent == []
    assert failed.records[0]["error"]["kind"] == "telegram"
