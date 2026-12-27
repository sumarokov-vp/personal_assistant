from logging import WARNING, basicConfig, getLogger
from os import environ
from pathlib import Path
from signal import SIGINT, SIGTERM, Signals, signal
from threading import Event
from types import FrameType

from bot_framework.platform.telegram import TelegramMessageCore
from dotenv import load_dotenv

from src.app_migrations import apply_migrations
from workers.notifier.composition import (
    build_dropbox_boundary,
    start_agent_notifications,
    start_sweeper,
)
from workers.notifier.notifier_settings import NotifierSettings

logger = getLogger(__name__)

TOKEN_LEAKING_LOGGERS = ("TeleBot", "urllib3", "requests")


def configure_logging(level: str) -> None:
    basicConfig(level=level.upper())
    for name in TOKEN_LEAKING_LOGGERS:
        getLogger(name).setLevel(WARNING)


def stop_on_signals() -> Event:
    stopped = Event()

    def stop(signum: int, _frame: FrameType | None) -> None:
        logger.info("Notifier got %s, stopping", Signals(signum).name)
        stopped.set()

    for signum in (SIGTERM, SIGINT):
        signal(signum, stop)
    return stopped


def main(settings: NotifierSettings, stopped: Event) -> None:
    apply_migrations(settings.database_url)
    dropbox_boundary = (
        build_dropbox_boundary(settings.dropbox_root) if settings.dropbox_root else None
    )
    telegram = TelegramMessageCore(bot_token=settings.bot_token)
    start_sweeper(settings.work_dir, settings.dropbox_root)
    start_agent_notifications(
        rabbitmq_url=settings.rabbitmq_url,
        database_url=settings.database_url,
        message_sender=telegram.message_sender,
        document_sender=telegram.document_sender,
        owner_telegram_id=settings.owner_telegram_id,
        dropbox_boundary=dropbox_boundary,
    )
    logger.info("Notifier started, Telegram updates are not read")
    stopped.wait()
    logger.info("Notifier stopped")


if __name__ == "__main__":
    load_dotenv(dotenv_path=Path(__file__).parent.parent.parent / ".env")
    configure_logging(environ.get("LOG_LEVEL") or "INFO")
    try:
        main(NotifierSettings.from_env(environ), stop_on_signals())
    except Exception:
        logger.exception("Notifier failed")
        raise
