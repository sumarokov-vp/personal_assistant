from unittest.mock import MagicMock, Mock

import pytest

from workers.bot import __main__ as bot_main


class StartReached(Exception):  # noqa: N818
    pass


def test_bot_and_app_migrations_run_inside_migration_guard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []
    guard = MagicMock()
    guard.return_value.__enter__.side_effect = lambda: calls.append("guard taken")
    guard.return_value.__exit__.side_effect = lambda *_: calls.append("guard released")
    monkeypatch.setattr(bot_main, "MigrationGuard", guard)
    monkeypatch.setattr(
        bot_main, "BotApplication", Mock(side_effect=lambda **_: calls.append("bot"))
    )
    monkeypatch.setattr(
        bot_main, "apply_migrations", Mock(side_effect=lambda _: calls.append("app"))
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

    guard.assert_called_once_with("postgres://bot-db")
    assert calls == ["guard taken", "bot", "app", "guard released"]
