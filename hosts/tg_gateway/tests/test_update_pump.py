import json
from pathlib import Path
from typing import Any

import pytest

from tg_gateway.inbound.offset_store import OffsetStore
from tg_gateway.inbound.update_pump import UpdatePump
from tg_gateway.inbound.update_routing import UpdateRouting

BOT = "most_a_sumarokov_bot"
CHAT = -5522484542


class BrokerNackError(Exception):
    pass


class FakeSource:
    def __init__(self, updates: list[dict[str, Any]]) -> None:
        self.updates = updates
        self.offsets: list[int | None] = []

    def get_updates(
        self, offset: int | None, timeout_seconds: int
    ) -> list[dict[str, Any]]:
        self.offsets.append(offset)
        return [
            update
            for update in self.updates
            if offset is None or update["update_id"] >= offset
        ]


class FakePublisher:
    def __init__(self, fail_on: int | None = None) -> None:
        self.published: list[tuple[str, dict[str, Any]]] = []
        self.fail_on = fail_on

    def publish(self, routing_key: str, body: bytes) -> None:
        update = json.loads(body)
        if update["update_id"] == self.fail_on:
            raise BrokerNackError
        self.published.append((routing_key, update))


def message(update_id: int, chat_id: int = CHAT) -> dict[str, Any]:
    return {
        "update_id": update_id,
        "message": {"message_id": update_id, "chat": {"id": chat_id}, "text": "x"},
    }


def pump(
    source: FakeSource, publisher: FakePublisher, offsets: OffsetStore
) -> UpdatePump:
    return UpdatePump(BOT, source, publisher, offsets, UpdateRouting(), poll_seconds=0)


def test_update_published_with_bot_and_chat_key(tmp_path: Path):
    publisher = FakePublisher()
    pump(
        FakeSource([message(10)]), publisher, OffsetStore(tmp_path / "offset")
    ).pump_once()

    assert publisher.published == [(f"{BOT}.{CHAT}", message(10))]


def test_offset_saved_after_all_confirmed(tmp_path: Path):
    offsets = OffsetStore(tmp_path / "offset")
    pump(FakeSource([message(10), message(11)]), FakePublisher(), offsets).pump_once()

    assert offsets.load() == 12
    assert (tmp_path / "offset").read_text() == "12\n"


def test_offset_not_saved_without_broker_confirm(tmp_path: Path):
    offsets = OffsetStore(tmp_path / "offset")
    offsets.save(10)
    publisher = FakePublisher(fail_on=11)
    source = FakeSource([message(10), message(11), message(12)])

    with pytest.raises(BrokerNackError):
        pump(source, publisher, offsets).pump_once()

    assert offsets.load() == 10
    # Следующий цикл просит у Telegram ту же пачку
    publisher.fail_on = None
    pump(source, publisher, offsets).pump_once()
    assert source.offsets == [10, 10]
    assert offsets.load() == 13


def test_no_updates_leaves_offset(tmp_path: Path):
    offsets = OffsetStore(tmp_path / "offset")
    pump(FakeSource([]), FakePublisher(), offsets).pump_once()

    assert not (tmp_path / "offset").exists()


def test_initial_offset_used_until_own_state_appears(tmp_path: Path):
    initial = tmp_path / "agent-chat-offset"
    initial.write_text("500\n")
    offsets = OffsetStore(tmp_path / "state" / "offset", initial)
    source = FakeSource([message(499), message(500)])

    pump(source, FakePublisher(), offsets).pump_once()

    assert source.offsets == [500]
    assert offsets.load() == 501
    initial.write_text("1\n")
    assert offsets.load() == 501


def test_missing_initial_offset_file_reads_from_unconfirmed(tmp_path: Path):
    offsets = OffsetStore(tmp_path / "offset", tmp_path / "absent")

    assert offsets.load() is None
