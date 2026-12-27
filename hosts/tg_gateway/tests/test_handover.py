"""Передача чата от прежнего бота преемнику: два бота, общая доска, публикация — в список."""

import json
import logging
from pathlib import Path
from typing import Any

import pytest

from tg_gateway.handover.chat_state_store import ChatStateStore
from tg_gateway.handover.handover_board import HandoverBoard
from tg_gateway.handover.handover_outcome import HandoverOutcome
from tg_gateway.settings.chat_settings import ChatSettings
from tg_gateway.telegram.telegram_network_error import TelegramNetworkError
from tg_gateway.updates.telegram_update import TelegramUpdate

OLD = "most_a_sumarokov_bot"
NEW = "sumarokov_personal_assistant_bot"
CHAT = -5522484542
NOW = 1_800_000_000
JOIN = NOW + 100

PUBLISHED = HandoverOutcome.PUBLISHED
DUPLICATE = HandoverOutcome.DUPLICATE
NOT_ACTIVE = HandoverOutcome.NOT_ACTIVE
MEMBERSHIP = HandoverOutcome.MEMBERSHIP


class FakeRights:
    def __init__(self) -> None:
        self.reads_all = True
        self.status: str | None = "member"
        self.error: Exception | None = None

    def can_read_all_messages(self) -> bool:
        if self.error is not None:
            raise self.error
        return self.reads_all

    def status_in(self, chat_id: int) -> str | None:
        return self.status


class BrokerDownError(Exception):
    pass


class Gateway:
    """Доска с состоянием на диске; restart — новый процесс с тем же каталогом."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self.rights = {OLD: FakeRights(), NEW: FakeRights()}
        self.now = NOW
        self.published: list[tuple[str, int]] = []
        self.broker_down = False
        self.next_id = {OLD: 1000, NEW: 50}
        self.restart()

    def restart(self, bots: tuple[str, ...] = (OLD, NEW)) -> None:
        self.board = HandoverBoard(
            [ChatSettings(CHAT, (), bots)],
            ChatStateStore(self.directory),
            self.rights,
            clock=lambda: self.now,
        )

    def feed(self, bot: str, update: dict[str, Any]) -> HandoverOutcome:
        def publish() -> None:
            if self.broker_down:
                raise BrokerDownError
            self.published.append((bot, update["update_id"]))

        return self.board.accept(bot, CHAT, TelegramUpdate.parse(update), publish)

    def update(
        self, bot: str, kind: str, payload: dict[str, Any], chat_type: str = "group"
    ) -> dict[str, Any]:
        self.next_id[bot] += 1
        return {
            "update_id": self.next_id[bot],
            kind: {"chat": {"id": CHAT, "type": chat_type}, **payload},
        }

    def message(self, bot: str, text: str, date: int, **fields: Any) -> dict[str, Any]:
        return self.update(
            bot,
            fields.pop("kind", "message"),
            {
                # message_id у каждого бота свой
                "message_id": self.next_id[bot],
                "from": {"id": 7},
                "date": date,
                "text": text,
                **fields,
            },
        )

    def say(self, bot: str, text: str, date: int, **fields: Any) -> HandoverOutcome:
        return self.feed(bot, self.message(bot, text, date, **fields))

    def member(
        self,
        bot: str,
        date: int,
        status: str = "member",
        was: str = "left",
        chat_type: str = "group",
        **new: Any,
    ) -> dict[str, Any]:
        return self.update(
            bot,
            "my_chat_member",
            {
                "date": date,
                "old_chat_member": {"status": was},
                "new_chat_member": {"status": status, **new},
            },
            chat_type,
        )

    def joined(self, bot: str, date: int = JOIN, **fields: Any) -> HandoverOutcome:
        return self.feed(bot, self.member(bot, date, **fields))

    def left(self, bot: str, date: int) -> HandoverOutcome:
        return self.feed(bot, self.member(bot, date, status="left", was="member"))

    @property
    def active(self) -> str:
        return self.board.senders(CHAT)[0]


@pytest.fixture
def gateway(tmp_path: Path) -> Gateway:
    return Gateway(tmp_path / "chats")


def test_before_handover_old_bot_publishes(gateway: Gateway):
    assert gateway.active == OLD
    assert gateway.say(OLD, "раз", NOW) is PUBLISHED
    assert gateway.say(OLD, "два", NOW + 1) is PUBLISHED


def test_successor_joined_takes_over(gateway: Gateway):
    assert gateway.joined(NEW) is MEMBERSHIP

    assert gateway.active == NEW
    # Прежний прислал раньше преемника — ждём сообщение от преемника
    assert gateway.say(OLD, "после", JOIN + 1) is NOT_ACTIVE
    assert gateway.say(NEW, "после", JOIN + 1) is PUBLISHED
    assert [bot for bot, _ in gateway.published] == [NEW]


def test_handover_survives_restart(gateway: Gateway):
    gateway.joined(NEW)
    gateway.say(NEW, "после", JOIN)
    gateway.restart()

    assert gateway.active == NEW
    assert gateway.say(OLD, "после", JOIN) is DUPLICATE


def test_restricted_but_member_counts_as_present(gateway: Gateway):
    gateway.joined(NEW, status="restricted", is_member=False)
    assert gateway.active == OLD
    gateway.joined(NEW, JOIN + 1, status="restricted", is_member=True)
    assert gateway.active == NEW


def test_message_from_successor_takes_over_when_join_was_missed(gateway: Gateway):
    assert gateway.say(NEW, "привет", JOIN) is PUBLISHED

    assert gateway.active == NEW
    assert gateway.say(OLD, "привет", JOIN) is DUPLICATE


def test_edit_takes_over_at_edit_time_not_at_original_date(gateway: Gateway):
    gateway.say(NEW, "правка", NOW - 5000, kind="edited_message", edit_date=JOIN)

    # Прежний ещё не успел отдать то, что написали между сообщением и его правкой
    assert gateway.say(OLD, "между", NOW) is PUBLISHED


def test_race_old_published_first(gateway: Gateway):
    assert gateway.say(OLD, "гонка", JOIN + 1) is PUBLISHED
    gateway.joined(NEW)

    assert gateway.say(NEW, "гонка", JOIN + 1) is DUPLICATE


def test_race_successor_published_first(gateway: Gateway):
    gateway.joined(NEW)
    assert gateway.say(NEW, "гонка", JOIN) is PUBLISHED

    assert gateway.say(OLD, "гонка", JOIN) is DUPLICATE


def test_late_message_from_before_handover_is_not_lost(gateway: Gateway):
    gateway.joined(NEW)

    assert gateway.say(OLD, "до перехода", JOIN - 1) is PUBLISHED
    # Правка старого сообщения: преемник её мог не увидеть
    assert (
        gateway.say(
            OLD, "исправлено", JOIN - 1, kind="edited_message", edit_date=JOIN + 50
        )
        is PUBLISHED
    )


def test_two_equal_messages_in_one_second_both_published_once(gateway: Gateway):
    assert gateway.say(OLD, "+", JOIN) is PUBLISHED
    gateway.joined(NEW)

    assert gateway.say(NEW, "+", JOIN) is DUPLICATE
    assert gateway.say(NEW, "+", JOIN) is PUBLISHED
    assert gateway.say(OLD, "+", JOIN) is DUPLICATE
    assert len(gateway.published) == 2


def test_different_attachments_are_different_messages(gateway: Gateway):
    gateway.say(OLD, "", JOIN, photo=[{"file_id": "a", "file_unique_id": "A"}])
    gateway.joined(NEW)

    assert (
        gateway.say(NEW, "", JOIN, photo=[{"file_id": "x", "file_unique_id": "A"}])
        is DUPLICATE
    )
    assert (
        gateway.say(NEW, "", JOIN, photo=[{"file_id": "y", "file_unique_id": "B"}])
        is PUBLISHED
    )


def test_redelivered_batch_published_once(gateway: Gateway):
    first = gateway.message(OLD, "+", NOW)
    second = gateway.message(OLD, "+", NOW)
    assert gateway.feed(OLD, first) is PUBLISHED
    gateway.broker_down = True
    with pytest.raises(BrokerDownError):
        gateway.feed(OLD, second)

    gateway.broker_down = False
    assert gateway.feed(OLD, first) is DUPLICATE
    assert gateway.feed(OLD, second) is PUBLISHED


def test_redelivered_old_membership_does_not_return_chat(gateway: Gateway):
    batch = [
        gateway.member(NEW, JOIN),
        gateway.message(NEW, "внутри", JOIN + 1),
        gateway.member(NEW, JOIN + 2, status="left", was="member"),
    ]
    for update in batch:
        gateway.feed(NEW, update)
    gateway.feed(NEW, batch[0])
    assert gateway.feed(NEW, batch[1]) is DUPLICATE

    assert gateway.active == OLD
    assert gateway.say(OLD, "после", JOIN + 3) is PUBLISHED


def test_privacy_mode_keeps_old_bot(gateway: Gateway, caplog: pytest.LogCaptureFixture):
    gateway.rights[NEW].reads_all = False
    gateway.joined(NEW)

    assert gateway.active == OLD
    assert "/setprivacy" in caplog.text
    assert caplog.records[-1].levelno == logging.ERROR
    assert gateway.say(OLD, "после", JOIN + 1) is PUBLISHED

    # Выключили privacy, но бота не перезаводили — в этом чате он всё ещё видит не всё
    gateway.rights[NEW].reads_all = True
    assert gateway.say(NEW, "/команда", JOIN + 2) is NOT_ACTIVE
    assert gateway.active == OLD

    gateway.left(NEW, JOIN + 3)
    gateway.joined(NEW, JOIN + 4)
    assert gateway.active == NEW


def test_admin_and_channel_need_no_privacy_check(tmp_path: Path):
    for status, chat_type in (("administrator", "group"), ("member", "channel")):
        gateway = Gateway(tmp_path / chat_type)
        gateway.rights[NEW].reads_all = False
        gateway.joined(NEW, status=status, chat_type=chat_type)
        assert gateway.active == NEW


def test_join_not_forgotten_when_rights_check_failed(gateway: Gateway):
    join = gateway.member(NEW, JOIN)
    gateway.rights[NEW].error = TelegramNetworkError("getMe: URLError")
    with pytest.raises(TelegramNetworkError):
        gateway.feed(NEW, join)

    gateway.rights[NEW].error = None
    gateway.feed(NEW, join)
    assert gateway.active == NEW


def test_successor_removed_returns_chat_to_old_bot(gateway: Gateway):
    gateway.joined(NEW)
    gateway.left(NEW, JOIN + 50)

    assert gateway.active == OLD
    assert gateway.say(OLD, "после отката", JOIN + 51) is PUBLISHED
    # Преемник отдал из своей очереди то, что видел до ухода
    assert gateway.say(NEW, "до отката", JOIN + 49) is PUBLISHED
    assert gateway.active == OLD


def test_old_bot_sees_successor_leaving_before_successor_reports_it(gateway: Gateway):
    gateway.joined(NEW)
    gateway.say(OLD, "", JOIN + 50, left_chat_member={"id": 8, "username": NEW})

    assert gateway.active == OLD
    assert gateway.say(OLD, "сразу после", JOIN + 51) is PUBLISHED
    gateway.left(NEW, JOIN + 50)
    assert gateway.active == OLD


def test_old_bot_removed_leaves_chat_to_successor(gateway: Gateway):
    gateway.left(OLD, JOIN)

    assert gateway.active == NEW
    # Был ли преемник в чате, неизвестно; прежнего вернули — он точно есть
    gateway.joined(OLD, JOIN + 10)
    assert gateway.active == OLD


def test_nobody_else_in_chat_even_blind_successor_takes_over(
    gateway: Gateway, caplog: pytest.LogCaptureFixture
):
    gateway.rights[NEW].reads_all = False
    gateway.joined(NEW)
    gateway.left(OLD, JOIN + 10)

    assert gateway.active == NEW
    assert "больше в чате никого" in caplog.text


def test_active_removed_from_config_falls_back_to_first(gateway: Gateway):
    gateway.joined(NEW)
    gateway.restart(bots=(OLD,))

    assert gateway.active == OLD
    assert gateway.say(OLD, "после", JOIN + 1) is PUBLISHED
    assert gateway.say(NEW, "после", JOIN + 2) is HandoverOutcome.FOREIGN_BOT


def test_state_has_no_text_and_is_pruned(gateway: Gateway):
    gateway.say(OLD, "секретный текст", NOW)
    file = gateway.directory / f"{CHAT}.json"
    raw = file.read_text()
    assert "секретный" not in raw
    assert "\\u0441" not in raw
    assert len(json.loads(raw)["messages"]) == 1

    gateway.now += 49 * 3600
    gateway.say(OLD, "новый", gateway.now)
    assert len(json.loads(file.read_text())["messages"]) == 1


@pytest.mark.parametrize("content", ["", "{", "[]", '{"active": 1}', "null"])
def test_broken_state_is_error_and_clean_sheet(
    gateway: Gateway, caplog: pytest.LogCaptureFixture, content: str
):
    gateway.joined(NEW)
    (gateway.directory / f"{CHAT}.json").write_text(content)
    gateway.restart()

    assert gateway.active == OLD
    assert "начинаю с чистого листа" in caplog.text
    assert caplog.records[-1].levelno == logging.ERROR
    assert gateway.say(NEW, "жив", JOIN + 1) is PUBLISHED
    assert gateway.active == NEW
