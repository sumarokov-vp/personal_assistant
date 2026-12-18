import logging
from types import TracebackType
from typing import Self

import psycopg
from psycopg.rows import class_row

from src.app_migrations.services.migration_guard.stale_yoyo_lock import StaleYoyoLock

logger = logging.getLogger(__name__)

MIGRATION_ADVISORY_LOCK_KEY = 0x70615F6D696772
AI_MIGRATION_ADVISORY_LOCK_KEY = 0x70615F61695F6D67


class MigrationGuard:
    def __init__(
        self, database_url: str, lock_key: int = MIGRATION_ADVISORY_LOCK_KEY
    ) -> None:
        self._database_url = database_url
        self._lock_key = lock_key
        self._connection: psycopg.Connection | None = None

    def __enter__(self) -> Self:
        connection = psycopg.connect(self._database_url, autocommit=True)
        self._connection = connection
        self._acquire(connection)
        self._release_stale_yoyo_locks(connection)
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        if self._connection is not None:
            self._connection.close()
            self._connection = None

    def _acquire(self, connection: psycopg.Connection) -> None:
        acquired = connection.execute(
            "SELECT pg_try_advisory_lock(%s)", (self._lock_key,)
        ).fetchone()
        if acquired is not None and acquired[0]:
            return
        logger.info(
            "Migration guard: another migrator holds advisory lock %s, waiting",
            self._lock_key,
        )
        connection.execute("SELECT pg_advisory_lock(%s)", (self._lock_key,))

    def _release_stale_yoyo_locks(self, connection: psycopg.Connection) -> None:
        table = connection.execute(
            "SELECT relnamespace::regnamespace::text FROM pg_class "
            "WHERE oid = to_regclass('yoyo_lock')"
        ).fetchone()
        if table is None:
            return
        schema = table[0]
        with connection.cursor(row_factory=class_row(StaleYoyoLock)) as cursor:
            stale_locks = cursor.execute(
                "DELETE FROM yoyo_lock RETURNING locked, ctime, pid"
            ).fetchall()
        for stale in stale_locks:
            logger.warning(
                "Migration guard: removed stale yoyo lock %s.yoyo_lock (locked=%s, "
                "ctime=%s, pid=%s) left by a migrator that died holding it",
                schema,
                stale.locked,
                stale.ctime,
                stale.pid,
            )
