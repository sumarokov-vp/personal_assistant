from collections.abc import Mapping
from pathlib import Path

from pydantic import BaseModel

from src.files.work_folder.work_folder import DEFAULT_WORK_DIR


class NotifierSettings(BaseModel):
    bot_token: str
    owner_telegram_id: int
    database_url: str
    rabbitmq_url: str
    dropbox_root: Path | None = None
    work_dir: Path = DEFAULT_WORK_DIR

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "NotifierSettings":
        dropbox_root = env.get("DROPBOX_ROOT")
        return cls(
            bot_token=_require(env, "BOT_TOKEN"),
            owner_telegram_id=_owner_telegram_id(env),
            database_url=_require(env, "BOT_DB_URL"),
            rabbitmq_url=_require(env, "RABBITMQ_URL"),
            dropbox_root=Path(dropbox_root) if dropbox_root else None,
            work_dir=Path(env.get("PA_WORK_DIR") or DEFAULT_WORK_DIR),
        )


def _require(env: Mapping[str, str], name: str) -> str:
    value = env.get(name)
    if not value:
        raise ValueError(f"{name} environment variable is required")
    return value


def _owner_telegram_id(env: Mapping[str, str]) -> int:
    value = _require(env, "OWNER_TELEGRAM_ID")
    if not value.isdecimal():
        raise ValueError("OWNER_TELEGRAM_ID must be a numeric Telegram user id")
    return int(value)
