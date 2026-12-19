from pathlib import Path

from bot_framework.app.migrations import apply_yoyo_migrations

MIGRATIONS_DIR = Path(__file__).parent / "sql"


def apply_migrations(database_url: str) -> int:
    return apply_yoyo_migrations(database_url, MIGRATIONS_DIR)
