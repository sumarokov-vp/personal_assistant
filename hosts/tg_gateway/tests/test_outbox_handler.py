import json
from typing import Any

import pytest

from tg_gateway.outbound.outbox_handler import OutboxHandler
from tg_gateway.retry_backoff import RetryBackoff
from tg_gateway.telegram.telegram_api_error import TelegramApiError
from tg_gateway.telegram.telegram_network_error import TelegramNetworkError

BOT = "most_a_sumarokov_bot"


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
        {"bot": BOT, "chat_id": -5522484542, "text": "привет", **fields}
    ).encode()


def handler(sender: FakeSender, failed: Any) -> OutboxHandler:
    return OutboxHandler({BOT: sender}, failed, RetryBackoff(first=3))


def test_sent_message_acked():
    sender, failed = FakeSender(), FakeFailed()

    decision = handler(sender, failed).handle(body(reply_to_message_id=5))

    assert decision.ack
    assert sender.sent == [
        {
            "chat_id": -5522484542,
            "text": "привет",
            "reply_parameters": {"message_id": 5, "allow_sending_without_reply": True},
        }
    ]
    assert failed.records == []


def test_telegram_400_goes_to_failed_and_acked():
    failed = FakeFailed()
    sender = FakeSender(TelegramApiError(400, "Bad Request: chat not found"))

    decision = handler(sender, failed).handle(body())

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
        handler(sender, BrokenFailed()).handle(body())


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

    decision = handler(FakeSender(error), failed).handle(body())

    assert not decision.ack
    assert decision.delay_seconds == 3
    assert failed.records == []


def test_429_requeued_after_retry_after():
    decision = handler(
        FakeSender(TelegramApiError(429, "Too Many Requests", retry_after=17)),
        FakeFailed(),
    ).handle(body())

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

    decision = handler(FakeSender(), failed).handle(raw)

    assert decision.ack
    assert failed.records[0]["error"]["kind"] == "bad_message"


def test_unknown_bot_goes_to_failed():
    failed = FakeFailed()

    decision = handler(FakeSender(), failed).handle(body(bot="other_bot"))

    assert decision.ack
    assert failed.records[0]["error"]["kind"] == "unknown_bot"
