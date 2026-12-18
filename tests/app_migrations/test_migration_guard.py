import logging
import os
import threading
from collections.abc import Iterator

import psycopg
import pytest
from bot_framework.app.migrations import apply_migrations as apply_bot_migrations

from src.app_migrations import MigrationGuard, apply_migrations

DEAD_MIGRATOR_PID = 1
SECOND_GUARD_WAIT_SECONDS = 1.0


@pytest.fixture
def database_url() -> Iterator[str]:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is not set: guard test needs real Postgres")
    with psycopg.connect(url, autocommit=True) as connection:
        connection.execute("DROP TABLE IF EXISTS yoyo_lock")
    yield url


def _leave_dead_yoyo_lock(database_url: str) -> None:
    with psycopg.connect(database_url, autocommit=True) as connection:
        connection.execute(
            """
            CREATE TABLE yoyo_lock (
                locked INT DEFAULT 1, ctime TIMESTAMP, pid INT NOT NULL,
                PRIMARY KEY (locked)
            )
            """
        )
        connection.execute(
            "INSERT INTO yoyo_lock (locked, ctime, pid) VALUES (1, %s, %s)",
            ("2026-12-17 10:28:59", DEAD_MIGRATOR_PID),
        )


def _yoyo_lock_rows(database_url: str) -> int:
    with psycopg.connect(database_url) as connection:
        row = connection.execute("SELECT count(*) FROM yoyo_lock").fetchone()
    return 0 if row is None else int(row[0])


def test_guard_without_yoyo_lock_table_lets_migrations_run(database_url: str):
    with MigrationGuard(database_url):
        apply_bot_migrations(database_url)
        apply_migrations(database_url)

    assert _yoyo_lock_rows(database_url) == 0


def test_guard_removes_lock_left_by_dead_migrator(
    database_url: str, caplog: pytest.LogCaptureFixture
):
    _leave_dead_yoyo_lock(database_url)

    with caplog.at_level(logging.WARNING), MigrationGuard(database_url):
        apply_bot_migrations(database_url)
        apply_migrations(database_url)

    assert _yoyo_lock_rows(database_url) == 0
    warning = next(r.message for r in caplog.records if "stale yoyo lock" in r.message)
    assert "pid=1" in warning
    assert "2026-12-17 10:28:59" in warning


def test_second_guard_waits_until_first_releases(database_url: str):
    second_entered = threading.Event()

    def enter_second_guard() -> None:
        with MigrationGuard(database_url):
            second_entered.set()

    with MigrationGuard(database_url):
        second = threading.Thread(target=enter_second_guard)
        second.start()
        assert not second_entered.wait(SECOND_GUARD_WAIT_SECONDS)

    second.join(timeout=10)
    assert second_entered.is_set()


def test_guard_lock_is_released_when_connection_dies(database_url: str):
    first = MigrationGuard(database_url)
    first.__enter__()
    with psycopg.connect(database_url, autocommit=True) as admin:
        admin.execute(
            """
            SELECT pg_terminate_backend(pid) FROM pg_locks
            WHERE locktype = 'advisory' AND granted AND pid <> pg_backend_pid()
              AND database = (
                  SELECT oid FROM pg_database WHERE datname = current_database()
              )
            """
        )

    with MigrationGuard(database_url):
        pass
    first.__exit__(None, None, None)
