import os
import signal
from collections.abc import Iterator
from pathlib import Path
from threading import Event, Timer
from unittest.mock import Mock

import pytest
from pika.spec import Basic, BasicProperties
from telebot import apihelper

from src.agent_notifications.services.rabbitmq_consumer import (
    RabbitMqNotificationConsumer,
)
from tests.agent_notifications.in_memory_notification_journal import (
    InMemoryNotificationJournal,
)
from workers.notifier import __main__ as notifier_main
from workers.notifier import composition
from workers.notifier.notifier_settings import NotifierSettings

OWNER_ID = 42
WAIT_SECONDS = 5


class TelegramApiSpy:
    def __init__(self) -> None:
        self.methods: list[str] = []

    def __call__(self, _token: str, method_name: str, **_: object) -> object:
        self.methods.append(method_name)
        return {
            "message_id": 1,
            "date": 0,
            "chat": {"id": OWNER_ID, "type": "private"},
        }


class StopConsumer(BaseException):
    pass


@pytest.fixture
def telegram_api(monkeypatch: pytest.MonkeyPatch) -> TelegramApiSpy:
    spy = TelegramApiSpy()
    monkeypatch.setattr(apihelper, "_make_request", spy)
    return spy


@pytest.fixture
def _signal_handlers() -> Iterator[None]:
    previous = {
        signum: signal.getsignal(signum) for signum in (signal.SIGTERM, signal.SIGINT)
    }
    yield
    for signum, handler in previous.items():
        signal.signal(signum, handler)


def _settings(tmp_path: Path) -> NotifierSettings:
    return NotifierSettings.from_env(
        {
            "BOT_TOKEN": "1:test",
            "OWNER_TELEGRAM_ID": str(OWNER_ID),
            "BOT_DB_URL": "postgres://unused",
            "RABBITMQ_URL": "amqp://unused",
            "PA_WORK_DIR": str(tmp_path / "work"),
        }
    )


def test_notification_goes_out_and_updates_are_never_read(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, telegram_api: TelegramApiSpy
) -> None:
    migrations = Mock()
    channel = Mock()
    stopped = Event()

    def consume_one(consumer: RabbitMqNotificationConsumer) -> None:
        consumer.on_message(
            channel,
            Basic.Deliver(delivery_tag=7),
            BasicProperties(message_id="m-1", user_id="agent-most"),
            "прогон кончился".encode(),
        )
        stopped.set()

    monkeypatch.setattr(notifier_main, "apply_migrations", migrations)
    monkeypatch.setattr(
        composition,
        "PostgresAgentNotificationRepository",
        Mock(return_value=InMemoryNotificationJournal()),
    )
    monkeypatch.setattr(RabbitMqNotificationConsumer, "consume", consume_one)

    guard = Timer(WAIT_SECONDS, stopped.set)
    guard.start()
    notifier_main.main(_settings(tmp_path), stopped)
    guard.cancel()

    migrations.assert_called_once_with("postgres://unused")
    assert telegram_api.methods == ["sendMessage"]
    channel.basic_ack.assert_called_once_with(delivery_tag=7)


@pytest.mark.usefixtures("_signal_handlers", "telegram_api")
@pytest.mark.parametrize("signum", [signal.SIGTERM, signal.SIGINT])
def test_signal_ends_main_without_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, signum: signal.Signals
) -> None:
    monkeypatch.setattr(notifier_main, "apply_migrations", Mock())
    monkeypatch.setattr(notifier_main, "start_agent_notifications", Mock())
    monkeypatch.setattr(notifier_main, "start_sweeper", Mock())
    stopped = notifier_main.stop_on_signals()

    Timer(0.1, os.kill, args=(os.getpid(), signum)).start()
    notifier_main.main(_settings(tmp_path), stopped)

    assert stopped.is_set()


def test_broken_consumer_reconnects_after_pause(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pauses: list[float] = []
    consumer = Mock()
    consumer.consume.side_effect = [ConnectionError("обрыв"), None, StopConsumer]
    monkeypatch.setattr(composition, "sleep", pauses.append)

    with pytest.raises(StopConsumer):
        composition.consume_agent_notifications_forever(consumer)

    assert pauses == [composition.AGENT_NOTIFICATIONS_RECONNECT_SECONDS] * 2


def test_sweeper_cleans_work_folder_and_overflow_only(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    sweeper = Mock()
    monkeypatch.setattr(composition, "Sweeper", sweeper)
    monkeypatch.setattr(composition, "Thread", Mock())

    composition.start_sweeper(tmp_path / "work", tmp_path / "Dropbox")

    sweeper.assert_called_once_with(
        [tmp_path / "work", tmp_path / "Dropbox" / "Personal Assistant"]
    )
