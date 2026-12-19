from types import TracebackType
from unittest.mock import Mock

import pytest
from bot_framework.app.migrations import MIGRATION_ADVISORY_LOCK_KEY, MigrationGuard

from workers.bot import __main__ as bot_main


class StartReached(Exception):  # noqa: N818
    pass


class HeldGuards:
    def __init__(self) -> None:
        self.keys: list[int] = []

    def install(self, monkeypatch: pytest.MonkeyPatch) -> None:
        held = self

        def enter(guard: MigrationGuard) -> MigrationGuard:
            held.keys.append(guard._lock_key)
            return guard

        def leave(
            guard: MigrationGuard,
            exc_type: type[BaseException] | None,
            exc: BaseException | None,
            traceback: TracebackType | None,
        ) -> None:
            held.keys.remove(guard._lock_key)

        monkeypatch.setattr(MigrationGuard, "__enter__", enter)
        monkeypatch.setattr(MigrationGuard, "__exit__", leave)


def test_bot_and_app_migrations_run_outside_library_guard_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    held = HeldGuards()
    held.install(monkeypatch)
    calls: list[tuple[str, list[int]]] = []
    monkeypatch.setattr(
        bot_main,
        "BotApplication",
        Mock(side_effect=lambda **_: calls.append(("bot", list(held.keys)))),
    )
    monkeypatch.setattr(
        bot_main,
        "apply_migrations",
        Mock(side_effect=lambda _: calls.append(("app", list(held.keys)))),
    )
    monkeypatch.setattr(bot_main, "admit_only_owner", Mock(side_effect=StartReached))
    monkeypatch.setattr(bot_main, "load_dotenv", Mock())
    for name, value in {
        "OWNER_TELEGRAM_ID": "1",
        "BOT_TOKEN": "1:test",
        "BOT_DB_URL": "postgres://bot-db",
        "REDIS_URL": "redis://unused",
        "AI_DB_URL": "postgres://unused",
        "AI_MODEL": "unused",
    }.items():
        monkeypatch.setenv(name, value)

    with pytest.raises(StartReached):
        bot_main.main()

    assert [name for name, _ in calls] == ["bot", "app"]
    for name, keys in calls:
        assert MIGRATION_ADVISORY_LOCK_KEY not in keys, (
            f"{name}: гард с ключом библиотеки уже взят снаружи — вложенный гард "
            "с тем же ключом ждал бы вечно"
        )
