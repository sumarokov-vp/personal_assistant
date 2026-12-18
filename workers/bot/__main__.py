from datetime import datetime, time
from logging import WARNING, basicConfig, getLogger
from os import getenv
from pathlib import Path
from tempfile import gettempdir
from threading import Thread
from time import sleep
from zoneinfo import ZoneInfo

import httpx
from ai_framework import AIApplication, BaseTool, Provider
from ai_framework.attachments.s3_attachment_store import S3AttachmentStore
from ai_framework.memory.postgres_memory_store import PostgresMemoryStore
from bot_framework.app import BotApplication
from bot_framework.platform.telegram import TelegramMessageCore
from dotenv import load_dotenv

from src.access.services.owner_gate import OwnerUpdateGate
from src.agent_notifications.repos import PostgresAgentNotificationRepository
from src.agent_notifications.services.delivery import AgentNotificationDelivery
from src.agent_notifications.services.dropbox_file_store import DropboxAgentFileStore
from src.agent_notifications.services.rabbitmq_consumer import (
    RabbitMqNotificationConsumer,
)
from src.agent_notifications.services.text_splitter import TelegramTextSplitter
from src.access.services.update_gate_installer import UpdateGateInstaller
from src.ai_tools import (
    AgentNotificationsTool,
    ColleagueMessagesTool,
    ColleagueSendTool,
    ColleaguesTool,
    MemoryCloseCommitmentTool,
    MemoryShowTool,
    MemoryUpsertCommitmentTool,
    MemoryUpsertDeadlineTool,
    MemoryUpsertTripTool,
    UntrustedColleagueMessageFrame,
    UntrustedNotificationFrame,
    WikiAppendTool,
    WikiCreatePageTool,
    WikiReadTool,
    WikiSearchTool,
)
from src.ai_tools.dropbox_propose_moves import DropboxProposeMovesTool
from src.ai_tools.dropbox_read import DropboxReadTool
from src.ai_tools.dropbox_save import DropboxSaveTool
from src.ai_tools.dropbox_search import DropboxSearchTool
from src.ai_tools.dropbox_tree import DropboxTreeTool
from src.ai_tools.dropbox_undo_moves import DropboxUndoMovesTool
from src.app_migrations import (
    MigrationGuard,
    apply_migrations,
    enter_with_ai_migrations_guarded,
)
from src.colleague_mail.repos import (
    PostgresColleagueMessageRepository,
    YamlColleagueDirectory,
)
from src.colleague_mail.services.body_parser import MailBodyParser
from src.colleague_mail.services.digest import ColleagueDigest, next_digest_at
from src.colleague_mail.services.entities import ColleagueMailSettings
from src.colleague_mail.services.publisher import RabbitMqMailPublisher
from src.colleague_mail.services.rabbitmq_consumer import (
    RabbitMqColleagueMailConsumer,
)
from src.colleague_mail.services.receiver import ColleagueMailReceiver
from src.colleague_mail.services.sender import ColleagueMailSender
from src.chat.actions.send_to_agent_action import SendToAgentAction
from src.chat.actions.system_prompt_builder import SystemPromptBuilder
from src.chat.actions.transcribe_voice_action import TranscribeVoiceAction
from src.chat.handlers.clear_command_handler import ClearCommandHandler
from src.chat.handlers.document_message_handler import DocumentMessageHandler
from src.chat.handlers.photo_message_handler import PhotoMessageHandler
from src.chat.handlers.text_message_handler import TextMessageHandler
from src.chat.handlers.voice_message_handler import VoiceMessageHandler
from src.dropbox.repos.postgres_dropbox_journal_repository import (
    PostgresDropboxJournalRepository,
)
from src.dropbox.repos.postgres_move_plan_repository import PostgresMovePlanRepository
from src.dropbox.services.boundary.dropbox_access_policy import DropboxAccessPolicy
from src.dropbox.services.boundary.dropbox_boundary import DropboxBoundary
from src.dropbox.services.move_canceller.move_plan_canceller import MovePlanCanceller
from src.dropbox.services.move_executor.move_plan_executor import MovePlanExecutor
from src.dropbox.services.move_planner.move_planner import MovePlanner
from src.dropbox.services.move_rollback.move_plan_rollback import MovePlanRollback
from src.dropbox.services.move_validator.move_plan_validator import MovePlanValidator
from src.dropbox.services.reader.dropbox_reader import DropboxReader
from src.dropbox.services.saver.dropbox_file_saver import DropboxFileSaver
from src.dropbox.services.search.dropbox_search import DropboxSearch
from src.dropbox.services.tree.dropbox_tree import DropboxTree
from src.files.overflow.overflow_folder import OVERFLOW_FOLDER_NAME
from src.files.readers.file_text_reader import FileTextReader
from src.files.sources.chat_attachments.chat_attachments import ChatAttachments
from src.files.sweeper.sweeper import Sweeper
from src.files.work_folder.work_folder import WorkFolder
from src.flows.dropbox_moves import (
    CancelMovePlanHandler,
    ExecuteMovePlanHandler,
    MovePlanCallbackGuard,
    MovePlanCardPresenter,
    MovePlanCardText,
    RollbackMovePlanHandler,
)
from src.memory.repos import (
    CommitmentRepository,
    DeadlineRepository,
    IWikiStorage,
    LocalFolderStorage,
    WhereaboutsRepository,
    WikiPageStorage,
)
from src.wiki import WikiFactory, WikiPageNotFoundError, WikiSettings
from src.wiki.search import WikiSearcher
from src.cases.repos.cases_http_client import CasesHttpClient
from src.scheduler.repos.scheduler_http_client import SchedulerHttpClient
from src.task_mirror.services.mirror_pass import MirrorPass
from src.task_mirror.services.outbound_mirror import TaskMirrorListener
from src.task_mirror.services.task_rescheduling import TaskRescheduler
from src.todoist.repos import TodoistHttpClient
from src.todoist.services.todoist_task_reader import TodoistTaskReader
from src.todoist.services.todoist_task_writer import TodoistTaskWriter
from src.gmail.repos.gmail_client import GmailClient
from workers.bot.cases_tools_factory import (
    CASES_VARIABLES,
    build_cases_client,
    build_cases_tools,
)
from workers.bot.scheduler_tools_factory import (
    SCHEDULER_API_VARIABLES,
    build_scheduler_client,
    build_scheduler_tools,
)
from workers.bot.colleague_mail_tool_gateway import ColleagueMailToolGateway
from workers.colleague_digest.composition import build_colleague_digest
from workers.memory_fill.memory_storage_kind import MemoryStorageKind
from workers.memory_fill.memory_storage_settings import (
    MemoryStorageSettings,
    read_memory_storage_settings,
)
from workers.memory_fill.owner_notifier import OwnerNotifier
from workers.bot.file_tools_factory import build_file_tools
from workers.bot.gmail_tools_factory import (
    GMAIL_VARIABLES,
    build_gmail_client,
    build_gmail_tools,
)
from workers.bot.todoist_tools_factory import (
    build_task_mirror,
    build_todoist_client,
    build_todoist_tools,
)
from workers.bot.telegram_tools_factory import (
    TELEGRAM_USER_SECRETS_VARIABLE,
    build_telegram_source,
    build_telegram_tools,
)
from workers.bot.recordings_factory import register_configured_recording_flow
from workers.bot.transcriber_factory import build_transcriber
from workers.scheduled_run.composition import start_scheduled_runs
from workers.scheduled_run.scheduler_settings import read_scheduler_settings
from workers.bot.whatsapp_tools_factory import (
    WHATSAPP_MACOS_SNAPSHOT_VARIABLE,
    WHATSAPP_WEB_URL_VARIABLE,
    build_whatsapp_source,
    build_whatsapp_tools,
)

logger = getLogger(__name__)

TOKEN_LEAKING_LOGGERS = ["TeleBot", "urllib3", "requests", "httpx", "anthropic"]

HISTORY_TURNS_LIMIT = 10
MAX_ATTACHMENT_BYTES = 10 * 1024 * 1024
# Лимит Claude на одну картинку (в base64): больше — отказ без вызова модели
MAX_IMAGE_BYTES = 5 * 1024 * 1024
CARD_LANGUAGE = "ru"
SUBSCRIPTION_HAS_NO_API_KEY = ""
GMAIL_HTTP_TIMEOUT_SECONDS = 30.0
DEFAULT_WORK_DIR = Path(gettempdir()) / "personal_assistant" / "files"
SWEEP_INTERVAL_SECONDS = 60 * 60
AGENT_NOTIFICATIONS_RECONNECT_SECONDS = 15
TODOIST_MIRROR_INTERVAL_SECONDS = 10 * 60
COLLEAGUE_MAIL_RECONNECT_SECONDS = 15
AGENT_FILE_LIMIT_BYTES = 50 * 1024 * 1024


def configure_logging(level: str) -> None:
    basicConfig(level=level.upper())
    for name in TOKEN_LEAKING_LOGGERS:
        getLogger(name).setLevel(WARNING)


def require_env(name: str) -> str:
    value = getenv(name)
    if not value:
        raise ValueError(f"{name} environment variable is required")
    return value


def require_owner_telegram_id() -> int:
    value = require_env("OWNER_TELEGRAM_ID")
    if not value.isdecimal():
        raise ValueError("OWNER_TELEGRAM_ID must be a numeric Telegram user id")
    return int(value)


def admit_only_owner(app: BotApplication, owner_telegram_id: int) -> None:
    if not isinstance(app.core, TelegramMessageCore):
        raise TypeError("Owner gate requires TelegramMessageCore")
    UpdateGateInstaller(OwnerUpdateGate(owner_telegram_id)).install(app.core.bot)


def build_dropbox_boundary(root: Path) -> DropboxBoundary:
    if not root.is_dir():
        raise ValueError(f"DROPBOX_ROOT={root} is not a directory")
    return DropboxBoundary(root=root, policy=DropboxAccessPolicy())


def build_dropbox_tools(
    boundary: DropboxBoundary, text_reader: FileTextReader
) -> list[BaseTool]:
    return [
        DropboxTreeTool(tree_builder=DropboxTree(boundary=boundary)),
        DropboxSearchTool(finder=DropboxSearch(boundary=boundary)),
        DropboxReadTool(
            reader=DropboxReader(boundary=boundary, text_reader=text_reader)
        ),
    ]


def build_dropbox_move_tools(
    boundary: DropboxBoundary, database_url: str, app: BotApplication
) -> list[BaseTool]:
    plans = PostgresMovePlanRepository(database_url=database_url)
    journal = PostgresDropboxJournalRepository(database_url=database_url)
    validator = MovePlanValidator(boundary=boundary)
    card = MovePlanCardPresenter(
        message_sender=app.message_sender,
        message_replacer=app.message_replacer,
        card_text=MovePlanCardText(
            phrase_repo=app.phrase_repo, language_code=CARD_LANGUAGE
        ),
        phrase_repo=app.phrase_repo,
        language_code=CARD_LANGUAGE,
    )
    guard = MovePlanCallbackGuard(
        callback_answerer=app.callback_answerer,
        plans=plans,
        phrase_repo=app.phrase_repo,
        language_code=CARD_LANGUAGE,
    )
    for handler in (
        ExecuteMovePlanHandler(
            callback_answerer=app.callback_answerer,
            guard=guard,
            executor=MovePlanExecutor(
                plans=plans, validator=validator, boundary=boundary, journal=journal
            ),
            card=card,
        ),
        CancelMovePlanHandler(
            callback_answerer=app.callback_answerer,
            guard=guard,
            canceller=MovePlanCanceller(plans=plans),
            card=card,
        ),
        RollbackMovePlanHandler(
            callback_answerer=app.callback_answerer,
            guard=guard,
            rollback=MovePlanRollback(plans=plans, boundary=boundary, journal=journal),
            card=card,
        ),
    ):
        app.callback_handler_registry.register(handler)
    return [
        DropboxProposeMovesTool(
            proposer=MovePlanner(validator=validator, plans=plans), card_sender=card
        ),
        DropboxUndoMovesTool(plans=plans, offer_sender=card),
    ]


def build_chat_attachments(
    ai_database_url: str, attachment_store: S3AttachmentStore
) -> ChatAttachments:
    return ChatAttachments(
        history=PostgresMemoryStore(ai_database_url), store=attachment_store
    )


def build_dropbox_save_tool(
    boundary: DropboxBoundary, database_url: str, work_folder: WorkFolder
) -> BaseTool:
    return DropboxSaveTool(
        work_files=work_folder,
        saver=DropboxFileSaver(
            boundary=boundary,
            journal=PostgresDropboxJournalRepository(database_url=database_url),
        ),
    )


def sweep_forever(sweeper: Sweeper) -> None:
    while True:
        try:
            for path in sweeper.sweep():
                logger.info("Sweeper removed %s", path)
        except OSError:
            logger.exception("Sweeper pass failed")
        sleep(SWEEP_INTERVAL_SECONDS)


def start_sweeper(work_dir: Path, dropbox_root: str | None) -> None:
    roots = [work_dir]
    if dropbox_root:
        roots.append(Path(dropbox_root) / OVERFLOW_FOLDER_NAME)
    Thread(
        target=sweep_forever, args=(Sweeper(roots),), name="files-sweeper", daemon=True
    ).start()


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
    app: BotApplication,
    owner_telegram_id: int,
    dropbox_boundary: DropboxBoundary | None,
) -> Thread | None:
    if not rabbitmq_url:
        logger.info("RABBITMQ_URL is not set, agent notifications consumer not started")
        return None
    consumer = RabbitMqNotificationConsumer(
        rabbitmq_url=rabbitmq_url,
        delivery=AgentNotificationDelivery(
            journal=PostgresAgentNotificationRepository(database_url=database_url),
            message_sender=app.message_sender,
            document_sender=app.document_sender,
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
    thread = Thread(
        target=consume_agent_notifications_forever,
        args=(consumer,),
        name="agent-notifications",
        daemon=True,
    )
    thread.start()
    return thread


def build_task_rescheduler(
    todoist: TodoistHttpClient, cases: CasesHttpClient
) -> TaskRescheduler:
    return TaskRescheduler(
        reader=TodoistTaskReader(todoist),
        writer=TodoistTaskWriter(todoist),
        cases=cases,
    )


def mirror_todoist_forever(mirror_pass: MirrorPass) -> None:
    while True:
        try:
            mirror_pass.run()
        except Exception as error:
            logger.warning("Todoist mirror pass failed, next try later: %s", error)
        sleep(TODOIST_MIRROR_INTERVAL_SECONDS)


def start_todoist_mirror(mirror_pass: MirrorPass | None) -> None:
    if mirror_pass is None:
        logger.info("TODOIST_TOKEN or CASES_* not set, Todoist mirror not started")
        return
    Thread(
        target=mirror_todoist_forever,
        args=(mirror_pass,),
        name="todoist-mirror",
        daemon=True,
    ).start()


def read_colleague_mail_settings() -> ColleagueMailSettings | None:
    mail_url = getenv("ASSISTANT_MAIL_URL")
    key = getenv("ASSISTANT_KEY")
    if not mail_url and not key:
        logger.info(
            "ASSISTANT_MAIL_URL and ASSISTANT_KEY are not set, colleague mail is off"
        )
        return None
    if not mail_url or not key:
        raise ValueError("ASSISTANT_MAIL_URL and ASSISTANT_KEY are required together")
    directory_file = getenv("ASSISTANT_DIRECTORY_FILE")
    return ColleagueMailSettings(
        mail_url=mail_url,
        key=key,
        directory_file=Path(directory_file) if directory_file else None,
    )


def consume_colleague_mail_forever(consumer: RabbitMqColleagueMailConsumer) -> None:
    while True:
        try:
            consumer.consume()
        except Exception:
            logger.exception("Colleague mail consumer failed, reconnecting")
        sleep(COLLEAGUE_MAIL_RECONNECT_SECONDS)


def start_colleague_mail(
    settings: ColleagueMailSettings | None, database_url: str
) -> Thread | None:
    if settings is None:
        return None
    consumer = RabbitMqColleagueMailConsumer(
        mail_url=settings.mail_url,
        inbox=settings.inbox,
        receiver=ColleagueMailReceiver(
            journal=PostgresColleagueMessageRepository(database_url=database_url),
            parser=MailBodyParser(),
            own_key=settings.key,
        ),
    )
    thread = Thread(
        target=consume_colleague_mail_forever,
        args=(consumer,),
        name="colleague-mail",
        daemon=True,
    )
    thread.start()
    return thread


def send_colleague_digest_forever(
    digest: ColleagueDigest, timezone: ZoneInfo, at: time
) -> None:
    while True:
        now = datetime.now(tz=timezone)
        sleep((next_digest_at(now, at) - now).total_seconds())
        try:
            digest.send()
        except Exception:
            logger.exception("Colleague digest failed, next attempt at the next term")


def start_colleague_digest(
    settings: ColleagueMailSettings | None,
    database_url: str,
    notifier: OwnerNotifier,
    timezone: ZoneInfo,
    at: time,
) -> Thread | None:
    if settings is None:
        return None
    digest = build_colleague_digest(
        database_url=database_url,
        directory_file=settings.directory_file,
        notifier=notifier,
    )
    thread = Thread(
        target=send_colleague_digest_forever,
        args=(digest, timezone, at),
        name="colleague-digest",
        daemon=True,
    )
    thread.start()
    logger.info("Colleague digest scheduled daily at %s %s", at, timezone.key)
    return thread


def build_colleague_mail_sender(
    settings: ColleagueMailSettings, database_url: str
) -> ColleagueMailSender:
    return ColleagueMailSender(
        publisher=RabbitMqMailPublisher(
            mail_url=settings.mail_url, account=settings.account
        ),
        journal=PostgresColleagueMessageRepository(database_url=database_url),
        own_key=settings.key,
    )


def build_colleague_directory(
    settings: ColleagueMailSettings,
) -> YamlColleagueDirectory | None:
    if settings.directory_file is None:
        logger.info("ASSISTANT_DIRECTORY_FILE is not set, colleague directory is empty")
        return None
    return YamlColleagueDirectory(settings.directory_file)


def build_colleague_mail_tools(
    settings: ColleagueMailSettings, database_url: str, timezone: ZoneInfo
) -> list[BaseTool]:
    directory = build_colleague_directory(settings)
    return [
        ColleaguesTool(directory=directory),
        ColleagueSendTool(
            gateway=ColleagueMailToolGateway(
                build_colleague_mail_sender(settings, database_url)
            ),
            directory=directory,
        ),
        ColleagueMessagesTool(
            journal=PostgresColleagueMessageRepository(database_url=database_url),
            frame=UntrustedColleagueMessageFrame(),
            timezone=timezone,
        ),
    ]


def build_configured_wiki_factory() -> WikiFactory | None:
    if not getenv("WIKI_DIR"):
        return None
    ssh_key_path = getenv("WIKI_SSH_KEY_PATH")
    return WikiFactory(
        WikiSettings(
            wiki_dir=Path(require_env("WIKI_DIR")),
            remote_url=require_env("WIKI_REMOTE_URL"),
            ssh_key_path=Path(ssh_key_path) if ssh_key_path else None,
        )
    )


def build_attachment_store() -> S3AttachmentStore:
    # AIApplication сам оборачивает хранилище в CachedAttachmentStore (LRU в памяти процесса)
    return S3AttachmentStore(
        endpoint_url=require_env("ATTACHMENTS_S3_ENDPOINT"),
        bucket=require_env("ATTACHMENTS_S3_BUCKET"),
        access_key=require_env("ATTACHMENTS_S3_ACCESS_KEY"),
        secret_key=require_env("ATTACHMENTS_S3_SECRET_KEY"),
        region=require_env("ATTACHMENTS_S3_REGION"),
    )


def build_wiki_tools(wiki_factory: WikiFactory) -> list[BaseTool]:
    reader = wiki_factory.create_reader()
    writer = wiki_factory.create_writer()
    return [
        WikiSearchTool(searcher=WikiSearcher(reader)),
        WikiReadTool(reader=reader),
        WikiCreatePageTool(creator=writer, lister=reader),
        WikiAppendTool(appender=writer),
    ]


def build_memory_storage(
    settings: MemoryStorageSettings, wiki_factory: WikiFactory | None
) -> IWikiStorage:
    if settings.kind is MemoryStorageKind.LOCAL:
        return LocalFolderStorage(settings.local_dir)
    if wiki_factory is None:
        raise ValueError("MEMORY_STORAGE=wiki requires WIKI_DIR")
    # тот же WikiFactory, что у wiki_*: общий замок на git-копию
    return WikiPageStorage(
        reader=wiki_factory.create_reader(),
        writer=wiki_factory.create_writer(),
        page_not_found_error=WikiPageNotFoundError,
    )


def build_memory_tools(storage: IWikiStorage, timezone: ZoneInfo) -> list[BaseTool]:
    deadlines = DeadlineRepository(storage)
    whereabouts = WhereaboutsRepository(storage)
    commitments = CommitmentRepository(storage)
    return [
        MemoryShowTool(
            deadlines=deadlines, whereabouts=whereabouts, commitments=commitments
        ),
        MemoryUpsertDeadlineTool(deadlines=deadlines, timezone=timezone),
        MemoryUpsertTripTool(whereabouts=whereabouts),
        MemoryUpsertCommitmentTool(commitments=commitments),
        MemoryCloseCommitmentTool(commitments=commitments),
    ]


def gmail_configured() -> bool:
    return any(getenv(name) for name in GMAIL_VARIABLES)


def build_configured_gmail_client() -> GmailClient | None:
    if not gmail_configured():
        return None
    return build_gmail_client(
        http=httpx.Client(timeout=GMAIL_HTTP_TIMEOUT_SECONDS),
        client_id=require_env("GMAIL_CLIENT_ID"),
        client_secret=require_env("GMAIL_CLIENT_SECRET"),
        refresh_token=require_env("GMAIL_REFRESH_TOKEN"),
    )


def build_configured_cases_client() -> CasesHttpClient | None:
    if not any(getenv(name) for name in CASES_VARIABLES):
        return None
    return build_cases_client(
        api_url=require_env("CASES_API_URL"), api_key=require_env("CASES_API_KEY")
    )


def build_configured_scheduler_client() -> SchedulerHttpClient | None:
    if not any(getenv(name) for name in SCHEDULER_API_VARIABLES):
        return None
    return build_scheduler_client(
        api_url=require_env("SCHEDULER_API_URL"),
        api_key=require_env("SCHEDULER_API_KEY"),
    )


def main() -> None:
    project_root = Path(__file__).parent.parent.parent
    load_dotenv(dotenv_path=project_root / ".env")
    configure_logging(getenv("LOG_LEVEL", "INFO"))

    owner_telegram_id = require_owner_telegram_id()
    bot_token = require_env("BOT_TOKEN")
    db_url = require_env("BOT_DB_URL")
    redis_url = require_env("REDIS_URL")
    ai_db_url = require_env("AI_DB_URL")
    ai_model = require_env("AI_MODEL")
    owner_timezone = ZoneInfo(getenv("OWNER_TIMEZONE", "Asia/Almaty"))
    colleague_mail = read_colleague_mail_settings()
    scheduler = read_scheduler_settings()
    colleague_digest_at = time.fromisoformat(getenv("COLLEAGUE_DIGEST_AT", "09:00"))

    voice_recognition_url = getenv("VOICE_RECOGNITION_URL", "http://localhost:8000")
    voice_recognition_api_key = getenv("VOICE_RECOGNITION_API_KEY")
    voice_recognition_mode = getenv("VOICE_RECOGNITION_MODE", "http")
    whisper_model = getenv("WHISPER_MODEL", "small")

    data_dir = project_root / "data"

    with MigrationGuard(db_url):
        app = BotApplication(
            bot_token=bot_token,
            database_url=db_url,
            redis_url=redis_url,
            phrases_json_path=data_dir / "phrases.json",
            languages_json_path=data_dir / "languages.json",
            roles_json_path=data_dir / "roles.json",
            use_class_middlewares=True,
        )
        apply_migrations(db_url)
    admit_only_owner(app, owner_telegram_id)

    attachment_store = build_attachment_store()

    dropbox_root = getenv("DROPBOX_ROOT")
    work_dir = Path(getenv("PA_WORK_DIR", str(DEFAULT_WORK_DIR)))
    start_sweeper(work_dir, dropbox_root)

    text_reader = FileTextReader()
    chat_attachments = build_chat_attachments(ai_db_url, attachment_store)
    dropbox_boundary = (
        build_dropbox_boundary(Path(dropbox_root)) if dropbox_root else None
    )

    tools: list[BaseTool] = []
    if dropbox_boundary is not None:
        tools.extend(build_dropbox_tools(dropbox_boundary, text_reader))
        tools.extend(build_dropbox_move_tools(dropbox_boundary, db_url, app))
        tools.append(
            build_dropbox_save_tool(dropbox_boundary, db_url, WorkFolder(work_dir))
        )

    wiki_factory = build_configured_wiki_factory()
    if wiki_factory is not None:
        tools.extend(build_wiki_tools(wiki_factory))
    memory_storage = build_memory_storage(read_memory_storage_settings(), wiki_factory)
    tools.extend(build_memory_tools(memory_storage, owner_timezone))
    tools.append(
        AgentNotificationsTool(
            journal=PostgresAgentNotificationRepository(database_url=db_url),
            frame=UntrustedNotificationFrame(),
            timezone=owner_timezone,
        )
    )
    if colleague_mail is not None:
        tools.extend(build_colleague_mail_tools(colleague_mail, db_url, owner_timezone))

    cases = build_configured_cases_client()
    todoist_token = getenv("TODOIST_TOKEN")
    todoist = build_todoist_client(todoist_token) if todoist_token else None
    mirror_listener: TaskMirrorListener | None = None
    mirror_pass: MirrorPass | None = None
    task_rescheduler: TaskRescheduler | None = None
    if todoist is not None and cases is not None:
        mirror_listener, mirror_pass = build_task_mirror(todoist, cases)
        task_rescheduler = build_task_rescheduler(todoist, cases)
    if cases is not None:
        tools.extend(
            build_cases_tools(
                cases,
                owner_timezone,
                task_recorded=mirror_listener,
                task_changed=mirror_listener,
                task_closed=mirror_listener,
                task_planner=task_rescheduler,
            )
        )
    if todoist is not None:
        tools.extend(build_todoist_tools(todoist, cases))

    scheduler_api = build_configured_scheduler_client()
    if scheduler_api is not None:
        tools.extend(build_scheduler_tools(scheduler_api, owner_timezone, cases))

    mail = build_configured_gmail_client()
    if mail is not None:
        tools.extend(build_gmail_tools(mail, WorkFolder(work_dir), dropbox_boundary))

    whatsapp = build_whatsapp_source(
        macos_snapshot_dir=getenv(WHATSAPP_MACOS_SNAPSHOT_VARIABLE),
        timezone=owner_timezone,
        work_dir=work_dir,
        web_url=getenv(WHATSAPP_WEB_URL_VARIABLE),
        web_token=getenv("WHATSAPP_WEB_TOKEN"),
    )
    if whatsapp is not None:
        tools.extend(build_whatsapp_tools(whatsapp, owner_timezone))
        logger.info(
            "WhatsApp Web fallback: %s",
            "on" if getenv(WHATSAPP_WEB_URL_VARIABLE) else "off",
        )

    telegram = build_telegram_source(
        getenv(TELEGRAM_USER_SECRETS_VARIABLE), owner_timezone, bot_token
    )
    if telegram is not None:
        tools.extend(build_telegram_tools(telegram, owner_timezone))

    tools.extend(
        build_file_tools(
            work_folder=WorkFolder(work_dir),
            text_reader=text_reader,
            chat_attachments=chat_attachments,
            dropbox_boundary=dropbox_boundary,
            mail=mail,
            whatsapp=whatsapp,
            telegram=telegram,
            max_image_bytes=MAX_IMAGE_BYTES,
            document_sender=app.document_sender,
            owner_chat_id=owner_telegram_id,
        )
    )

    logger.info("AI tools: %s", ", ".join(tool.name for tool in tools))

    connectors = [
        name
        for name, client in (
            ("tasks", todoist),
            ("gmail", mail),
            ("whatsapp", whatsapp),
            ("telegram", telegram),
            ("scheduler", scheduler_api),
        )
        if client is not None
    ]
    logger.info("Prompt connectors: %s", ", ".join(connectors) or "none")
    system_prompt_builder = SystemPromptBuilder(
        template=(data_dir / "system_prompt.txt").read_text(encoding="utf-8"),
        timezone=owner_timezone,
        connectors=connectors,
    )
    ai = AIApplication(
        api_key=SUBSCRIPTION_HAS_NO_API_KEY,
        provider=Provider.CLAUDE_SDK,
        model=ai_model,
        system_prompt=system_prompt_builder.build(),
        database_url=ai_db_url,
        tools=tools,
        history_turns_limit=HISTORY_TURNS_LIMIT,
        attachment_store=attachment_store,
    )

    message_sender = app.message_sender
    message_replacer = app.message_replacer

    send_to_agent_action = SendToAgentAction(
        ai=ai,
        system_prompt_builder=system_prompt_builder,
        message_sender=message_sender,
        message_replacer=message_replacer,
        message_deleter=app.message_deleter,
    )

    clear_handler = ClearCommandHandler(
        conversation_clearer=ai,
        message_sender=message_sender,
        role_repo=app.role_repo,
    )

    transcribe_voice_action = TranscribeVoiceAction(
        document_downloader=app.core.document_downloader,
        transcriber=build_transcriber(
            mode=voice_recognition_mode,
            http_base_url=voice_recognition_url,
            http_api_key=voice_recognition_api_key,
            whisper_model=whisper_model,
        ),
    )

    voice_message_handler = VoiceMessageHandler(
        transcribe_voice_action=transcribe_voice_action,
        send_to_agent_action=send_to_agent_action,
        message_sender=message_sender,
        message_replacer=message_replacer,
        message_deleter=app.message_deleter,
        role_repo=app.role_repo,
    )

    text_handler = TextMessageHandler(
        send_to_agent_action=send_to_agent_action,
        message_sender=message_sender,
        message_replacer=message_replacer,
        role_repo=app.role_repo,
    )

    photo_handler = PhotoMessageHandler(
        document_downloader=app.core.document_downloader,
        send_to_agent_action=send_to_agent_action,
        message_sender=message_sender,
        message_replacer=message_replacer,
        role_repo=app.role_repo,
        max_file_bytes=MAX_ATTACHMENT_BYTES,
        max_image_bytes=MAX_IMAGE_BYTES,
    )

    document_handler = DocumentMessageHandler(
        document_downloader=app.core.document_downloader,
        send_to_agent_action=send_to_agent_action,
        message_sender=message_sender,
        message_replacer=message_replacer,
        role_repo=app.role_repo,
        max_file_bytes=MAX_ATTACHMENT_BYTES,
        max_image_bytes=MAX_IMAGE_BYTES,
    )

    recordings_enabled = register_configured_recording_flow(
        app=app,
        storage=dropbox_boundary,
        work_folder=WorkFolder(work_dir),
        recognition_url=voice_recognition_url,
        recognition_api_key=voice_recognition_api_key,
    )

    app.core.message_handler_registry.register(
        handler=voice_message_handler,
        content_types=["voice"] if recordings_enabled else ["voice", "audio"],
    )

    app.core.message_handler_registry.register(
        handler=clear_handler,
        commands=["clear"],
        content_types=["text"],
    )

    app.core.message_handler_registry.register(
        handler=photo_handler,
        content_types=["photo"],
    )

    app.core.message_handler_registry.register(
        handler=document_handler,
        content_types=["document"],
    )

    app.core.message_handler_registry.register(
        handler=text_handler,
        content_types=["text"],
    )

    start_todoist_mirror(mirror_pass)
    start_agent_notifications(
        rabbitmq_url=getenv("RABBITMQ_URL"),
        database_url=db_url,
        app=app,
        owner_telegram_id=owner_telegram_id,
        dropbox_boundary=dropbox_boundary,
    )
    start_colleague_mail(colleague_mail, db_url)
    start_colleague_digest(
        settings=colleague_mail,
        database_url=db_url,
        notifier=OwnerNotifier(
            sender=app.message_sender, owner_chat_id=owner_telegram_id
        ),
        timezone=owner_timezone,
        at=colleague_digest_at,
    )

    with enter_with_ai_migrations_guarded(ai_db_url, ai):
        start_scheduled_runs(
            settings=scheduler,
            database_url=db_url,
            ai_model=ai_model,
            ai_database_url=ai_db_url,
            bot_tools=tools,
            attachment_store=attachment_store,
            bot_prompt=system_prompt_builder,
            cases=cases,
            timezone=owner_timezone,
            sender=app.message_sender,
            owner_chat_id=owner_telegram_id,
        )
        logger.info("Starting polling...")
        app.run()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        logger.info("Bot stopped by user")
    except Exception:
        logger.exception("Bot crashed")
        raise
