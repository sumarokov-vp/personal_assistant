from dataclasses import replace
from secrets import token_hex
from pathlib import Path
from unittest.mock import MagicMock, Mock
from zoneinfo import ZoneInfo

import pytest

from workers.bot import __main__ as bot_main
from workers.checkup import composition as checkup_composition
from workers.checkup.checkup_env import CheckupEnv
from workers.memory_fill import composition as memory_fill_composition
from workers.memory_fill.memory_fill_env import MemoryFillEnv
from workers.memory_fill.memory_storage_kind import MemoryStorageKind
from workers.memory_fill.memory_storage_settings import MemoryStorageSettings
from workers.scheduled_run import composition as scheduled_run_composition

AI_DB_URL = "postgres://ai-db?options=-csearch_path%3Dai"


class EntryReached(Exception):  # noqa: N818
    pass


class GuardedEntrySpy:
    def __init__(self) -> None:
        self.entries: list[tuple[str, object]] = []

    def __call__(self, ai_database_url: str, application: object) -> MagicMock:
        self.entries.append((ai_database_url, application))
        entry = MagicMock()
        entry.__enter__.side_effect = EntryReached
        return entry


def memory_fill_env(tmp_path: Path) -> MemoryFillEnv:
    return MemoryFillEnv(
        ai_model="unused",
        ai_db_url=AI_DB_URL,
        owner_timezone=ZoneInfo("Asia/Almaty"),
        memory_storage=MemoryStorageSettings(
            kind=MemoryStorageKind.LOCAL, local_dir=tmp_path
        ),
        wiki=None,
        dropbox_root=None,
        gmail=None,
        max_tool_rounds=1,
    )


def test_bot_enters_ai_under_ai_migrations_guard(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spy = GuardedEntrySpy()
    ai_application = Mock(side_effect=lambda **_: "bot ai")
    monkeypatch.setattr(bot_main, "enter_with_ai_migrations_guarded", spy)
    monkeypatch.setattr(bot_main, "AIApplication", ai_application)
    monkeypatch.setattr(bot_main, "MigrationGuard", MagicMock())
    monkeypatch.setattr(bot_main, "BotApplication", MagicMock())
    monkeypatch.setattr(bot_main, "apply_migrations", Mock())
    monkeypatch.setattr(bot_main, "admit_only_owner", Mock())
    monkeypatch.setattr(bot_main, "start_sweeper", Mock())
    monkeypatch.setattr(bot_main, "load_dotenv", Mock())
    for name in (
        "DROPBOX_ROOT",
        "WIKI_DIR",
        "CASES_API_URL",
        "CASES_API_KEY",
        "TODOIST_TOKEN",
        "GMAIL_CLIENT_ID",
        "GMAIL_CLIENT_SECRET",
        "GMAIL_REFRESH_TOKEN",
        "SCHEDULER_API_URL",
        "SCHEDULER_API_KEY",
        "SCHEDULER_AMQP_URL",
        "SCHEDULER_QUEUE",
        "RABBITMQ_URL",
        "ASSISTANT_MAIL_URL",
        "ASSISTANT_KEY",
        "WHATSAPP_MACOS_SNAPSHOT_DIR",
        "WHATSAPP_WEB_URL",
        "TELEGRAM_USER_SECRETS_FILE",
        "VOICE_RECOGNITION_API_KEY",
        "MEMORY_STORAGE",
    ):
        monkeypatch.delenv(name, raising=False)
    for name, value in {
        "OWNER_TELEGRAM_ID": "1",
        "BOT_TOKEN": "1:test",
        "BOT_DB_URL": "postgres://bot-db",
        "REDIS_URL": "redis://unused",
        "AI_DB_URL": AI_DB_URL,
        "AI_MODEL": "unused",
        "MEMORY_DIR": str(tmp_path / "memory"),
        "PA_WORK_DIR": str(tmp_path / "work"),
        "ATTACHMENTS_S3_ENDPOINT": "https://s3.invalid",
        "ATTACHMENTS_S3_BUCKET": "unused",
        "ATTACHMENTS_S3_REGION": "unused",
        "ATTACHMENTS_S3_ACCESS_KEY": "unused",
        "ATTACHMENTS_S3_SECRET_KEY": "unused",
    }.items():
        monkeypatch.setenv(name, value)

    with pytest.raises(EntryReached):
        bot_main.main()

    assert spy.entries == [(AI_DB_URL, "bot ai")]


def test_checkup_enters_ai_under_ai_migrations_guard(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spy = GuardedEntrySpy()
    monkeypatch.setattr(checkup_composition, "enter_with_ai_migrations_guarded", spy)
    monkeypatch.setattr(
        checkup_composition, "AIApplication", Mock(side_effect=lambda **_: "checkup ai")
    )
    env = CheckupEnv(
        memory_fill=memory_fill_env(tmp_path),
        todoist_token=token_hex(8),
        max_tool_rounds=1,
    )

    with pytest.raises(EntryReached):
        checkup_composition.run_checkup(env, "{today}", "{today}")

    assert spy.entries == [(AI_DB_URL, "checkup ai")]


def test_memory_fill_enters_ai_under_ai_migrations_guard(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spy = GuardedEntrySpy()
    monkeypatch.setattr(
        memory_fill_composition, "enter_with_ai_migrations_guarded", spy
    )
    monkeypatch.setattr(
        memory_fill_composition,
        "AIApplication",
        Mock(side_effect=lambda **_: "memory fill ai"),
    )

    with pytest.raises(EntryReached):
        memory_fill_composition.run_memory_fill(
            replace(memory_fill_env(tmp_path), dropbox_root=tmp_path), "{today}"
        )

    assert spy.entries == [(AI_DB_URL, "memory fill ai")]


def test_scheduled_runs_enter_ai_under_ai_migrations_guard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    spy = GuardedEntrySpy()
    monkeypatch.setattr(
        scheduled_run_composition, "enter_with_ai_migrations_guarded", spy
    )
    ai = Mock()
    consumer = Mock()

    with pytest.raises(EntryReached):
        scheduled_run_composition.consume_scheduled_runs_forever(
            ai, AI_DB_URL, consumer
        )

    assert spy.entries == [(AI_DB_URL, ai)]
    consumer.consume.assert_not_called()
