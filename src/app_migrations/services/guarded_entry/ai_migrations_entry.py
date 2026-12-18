from contextlib import AbstractContextManager

from src.app_migrations.services.guarded_entry.guarded_entry import GuardedEntry
from src.app_migrations.services.migration_guard import (
    AI_MIGRATION_ADVISORY_LOCK_KEY,
    MigrationGuard,
)


def enter_with_ai_migrations_guarded[T](
    ai_database_url: str, application: AbstractContextManager[T]
) -> GuardedEntry[T]:
    return GuardedEntry(
        guard=MigrationGuard(ai_database_url, lock_key=AI_MIGRATION_ADVISORY_LOCK_KEY),
        target=application,
    )
