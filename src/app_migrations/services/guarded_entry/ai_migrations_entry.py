from contextlib import AbstractContextManager

from bot_framework.app.migrations import MigrationGuard

from src.app_migrations.services.guarded_entry.ai_migration_lock_key import (
    AI_MIGRATION_ADVISORY_LOCK_KEY,
)
from src.app_migrations.services.guarded_entry.guarded_entry import GuardedEntry


def enter_with_ai_migrations_guarded[T](
    ai_database_url: str, application: AbstractContextManager[T]
) -> GuardedEntry[T]:
    return GuardedEntry(
        guard=MigrationGuard(ai_database_url, lock_key=AI_MIGRATION_ADVISORY_LOCK_KEY),
        target=application,
    )
