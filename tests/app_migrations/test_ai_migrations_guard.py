import logging
import os
import threading
from collections.abc import Iterator
from contextlib import nullcontext

import psycopg
import pytest
from psycopg import sql
from ai_framework import AIApplication, Provider
from bot_framework.app.migrations import MigrationGuard

from src.app_migrations import (
    AI_MIGRATION_ADVISORY_LOCK_KEY,
    enter_with_ai_migrations_guarded,
)

AI_SCHEMA_OPTION = "options=-csearch_path%3Dai"
DEAD_MIGRATOR_PID = 1
SECOND_ENTRY_TIMEOUT_SECONDS = 10.0


@pytest.fixture
def database_url() -> Iterator[str]:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is not set: guard test needs real Postgres")
    with psycopg.connect(url, autocommit=True) as connection:
        connection.execute("DROP SCHEMA IF EXISTS ai CASCADE")
        connection.execute("CREATE SCHEMA ai")
        connection.execute("DROP TABLE IF EXISTS public.yoyo_lock")
    yield url


@pytest.fixture
def ai_database_url(database_url: str) -> str:
    separator = "&" if "?" in database_url else "?"
    return f"{database_url}{separator}{AI_SCHEMA_OPTION}"


def _leave_dead_yoyo_lock(database_url: str, schema: str) -> None:
    with psycopg.connect(database_url, autocommit=True) as connection:
        table = sql.Identifier(schema, "yoyo_lock")
        connection.execute(
            sql.SQL(
                "CREATE TABLE {} (locked INT DEFAULT 1, ctime TIMESTAMP, "
                "pid INT NOT NULL, PRIMARY KEY (locked))"
            ).format(table)
        )
        connection.execute(
            sql.SQL("INSERT INTO {} (locked, ctime, pid) VALUES (1, %s, %s)").format(
                table
            ),
            ("2026-12-17 10:28:59", DEAD_MIGRATOR_PID),
        )


def _count(
    database_url: str, query: str, params: tuple[object, ...] | None = None
) -> int:
    with psycopg.connect(database_url) as connection:
        row = connection.execute(query, params).fetchone()
    return 0 if row is None else int(row[0])


def _ai_application(ai_database_url: str) -> AIApplication:
    return AIApplication(
        api_key="",
        provider=Provider.CLAUDE_SDK,
        model="unused",
        system_prompt="",
        database_url=ai_database_url,
        tools=[],
    )


def test_ai_entry_removes_dead_lock_in_ai_schema_only(
    database_url: str, ai_database_url: str, caplog: pytest.LogCaptureFixture
):
    _leave_dead_yoyo_lock(database_url, "ai")
    _leave_dead_yoyo_lock(database_url, "public")

    with (
        caplog.at_level(logging.WARNING),
        enter_with_ai_migrations_guarded(
            ai_database_url, _ai_application(ai_database_url)
        ),
    ):
        pass

    assert _count(database_url, "SELECT count(*) FROM ai.yoyo_lock") == 0
    assert _count(database_url, "SELECT count(*) FROM ai._yoyo_migration") > 0
    assert _count(database_url, "SELECT count(*) FROM public.yoyo_lock") == 1
    warning = next(r.message for r in caplog.records if "stale yoyo lock" in r.message)
    assert "ai.yoyo_lock" in warning
    assert "pid=1" in warning


def test_ai_guard_is_released_right_after_entry(
    database_url: str, ai_database_url: str
):
    second_entered = threading.Event()

    def enter_second() -> None:
        with enter_with_ai_migrations_guarded(ai_database_url, nullcontext()):
            second_entered.set()

    with enter_with_ai_migrations_guarded(
        ai_database_url, _ai_application(ai_database_url)
    ):
        held = _count(
            database_url,
            "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' "
            "AND ((classid::bigint << 32) | objid::bigint) = %s",
            (AI_MIGRATION_ADVISORY_LOCK_KEY,),
        )
        second = threading.Thread(target=enter_second)
        second.start()
        assert second_entered.wait(SECOND_ENTRY_TIMEOUT_SECONDS)
        second.join(timeout=SECOND_ENTRY_TIMEOUT_SECONDS)

    assert held == 0


def test_ai_guard_does_not_wait_for_library_migrations_guard(
    database_url: str, ai_database_url: str
):
    with (
        MigrationGuard(database_url),
        enter_with_ai_migrations_guarded(ai_database_url, nullcontext()),
    ):
        pass
