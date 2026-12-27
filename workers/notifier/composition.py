from logging import getLogger
from pathlib import Path
from threading import Thread
from time import sleep

from src.agent_notifications.repos import PostgresAgentNotificationRepository
from src.agent_notifications.services.delivery import AgentNotificationDelivery
from src.agent_notifications.services.delivery.protocols.i_owner_document_sender import (
    IOwnerDocumentSender,
)
from src.agent_notifications.services.delivery.protocols.i_owner_message_sender import (
    IOwnerMessageSender,
)
from src.agent_notifications.services.dropbox_file_store import DropboxAgentFileStore
from src.agent_notifications.services.rabbitmq_consumer import (
    RabbitMqNotificationConsumer,
)
from src.agent_notifications.services.text_splitter import TelegramTextSplitter
from src.dropbox.services.boundary.dropbox_access_policy import DropboxAccessPolicy
from src.dropbox.services.boundary.dropbox_boundary import DropboxBoundary
from src.files.overflow.overflow_folder import OVERFLOW_FOLDER_NAME
from src.files.sweeper.sweeper import Sweeper

logger = getLogger(__name__)

SWEEP_INTERVAL_SECONDS = 60 * 60
AGENT_NOTIFICATIONS_RECONNECT_SECONDS = 15
AGENT_FILE_LIMIT_BYTES = 50 * 1024 * 1024


def build_dropbox_boundary(root: Path) -> DropboxBoundary:
    if not root.is_dir():
        raise ValueError(f"DROPBOX_ROOT={root} is not a directory")
    return DropboxBoundary(root=root, policy=DropboxAccessPolicy())


def sweep_forever(sweeper: Sweeper) -> None:
    while True:
        try:
            for path in sweeper.sweep():
                logger.info("Sweeper removed %s", path)
        except OSError:
            logger.exception("Sweeper pass failed")
        sleep(SWEEP_INTERVAL_SECONDS)


def start_sweeper(work_dir: Path, dropbox_root: Path | None) -> None:
    roots = [work_dir]
    if dropbox_root is not None:
        roots.append(dropbox_root / OVERFLOW_FOLDER_NAME)
    Thread(
        target=sweep_forever, args=(Sweeper(roots),), name="files-sweeper", daemon=True
    ).start()


def build_agent_notifications_consumer(
    rabbitmq_url: str,
    database_url: str,
    message_sender: IOwnerMessageSender,
    document_sender: IOwnerDocumentSender,
    owner_telegram_id: int,
    dropbox_boundary: DropboxBoundary | None,
) -> RabbitMqNotificationConsumer:
    return RabbitMqNotificationConsumer(
        rabbitmq_url=rabbitmq_url,
        delivery=AgentNotificationDelivery(
            journal=PostgresAgentNotificationRepository(database_url=database_url),
            message_sender=message_sender,
            document_sender=document_sender,
            splitter=TelegramTextSplitter(),
            owner_chat_id=owner_telegram_id,
            file_store=(
                DropboxAgentFileStore(
                    dropbox=dropbox_boundary,
                    size_limit_bytes=AGENT_FILE_LIMIT_BYTES,
                )
                if dropbox_boundary is not None
                else None
            ),
        ),
    )


def consume_agent_notifications_forever(
    consumer: RabbitMqNotificationConsumer,
) -> None:
    while True:
        try:
            consumer.consume()
        except Exception:
            logger.exception("Agent notifications consumer failed, reconnecting")
        sleep(AGENT_NOTIFICATIONS_RECONNECT_SECONDS)


def start_agent_notifications(
    rabbitmq_url: str | None,
    database_url: str,
    message_sender: IOwnerMessageSender,
    document_sender: IOwnerDocumentSender,
    owner_telegram_id: int,
    dropbox_boundary: DropboxBoundary | None,
) -> Thread | None:
    if not rabbitmq_url:
        logger.info("RABBITMQ_URL is not set, agent notifications consumer not started")
        return None
    consumer = build_agent_notifications_consumer(
        rabbitmq_url=rabbitmq_url,
        database_url=database_url,
        message_sender=message_sender,
        document_sender=document_sender,
        owner_telegram_id=owner_telegram_id,
        dropbox_boundary=dropbox_boundary,
    )
    thread = Thread(
        target=consume_agent_notifications_forever,
        args=(consumer,),
        name="agent-notifications",
        daemon=True,
    )
    thread.start()
    return thread
