import argparse
import logging
import signal
import sys
import threading
from pathlib import Path
from types import FrameType

from tg_gateway.amqp.connection_factory import ConnectionFactory
from tg_gateway.gateway_lock import GatewayLock, GatewayLockedError
from tg_gateway.handover.chat_state_store import ChatStateStore
from tg_gateway.handover.handover_board import HandoverBoard
from tg_gateway.inbound.inbound_worker import InboundWorker
from tg_gateway.outbound.outbound_worker import OutboundWorker
from tg_gateway.outbound.protocols.i_message_sender import IMessageSender
from tg_gateway.settings.pass_secret_reader import PassSecretReader
from tg_gateway.settings.settings_error import SettingsError
from tg_gateway.settings.settings_loader import SettingsLoader
from tg_gateway.telegram.telegram_bot_api import TelegramBotApi

DEFAULT_STATE_DIR = "~/docker/personal_assistant/tg-gateway/state"
JOIN_SECONDS = 1.0

logger = logging.getLogger("tg_gateway")


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="tg-gateway", description="Шлюз Telegram ↔ RabbitMQ"
    )
    parser.add_argument(
        "--config", required=True, type=Path, help="yaml настроек (боты, чаты, брокер)"
    )
    parser.add_argument(
        "--state-dir",
        default=DEFAULT_STATE_DIR,
        help="каталог состояния: <бот>/offset, chats/<chat_id>.json, gateway.lock ("
        "умолчание %(default)s)",
    )
    parser.add_argument(
        "--initial-offset-file",
        action="append",
        default=[],
        metavar="[BOT=]PATH",
        help="стартовый offset, когда файла состояния бота ещё нет (offset agent-chat при "
        "переключении); без BOT= — для единственного бота",
    )
    return parser.parse_args(argv)


def initial_offsets(values: list[str], bots: list[str]) -> dict[str, Path]:
    result: dict[str, Path] = {}
    for value in values:
        bot, separator, path = value.partition("=")
        if not separator:
            if len(bots) != 1:
                raise SettingsError(
                    "--initial-offset-file без BOT= годится только для одного бота"
                )
            bot, path = bots[0], value
        if bot not in bots:
            raise SettingsError(f"--initial-offset-file: бота {bot} нет в настройках")
        result[bot] = Path(path).expanduser()
    return result


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(threadName)s: %(message)s",
    )
    # pika на INFO пишет каждое соединение — достаточно наших строк
    logging.getLogger("pika").setLevel(logging.WARNING)
    args = parse_args(sys.argv[1:] if argv is None else argv)
    state_dir = Path(args.state_dir).expanduser()
    lock = GatewayLock(state_dir / "gateway.lock")
    secrets = PassSecretReader()
    try:
        lock.acquire()
        settings = SettingsLoader().load(args.config)
        initial = initial_offsets(
            args.initial_offset_file, [bot.name for bot in settings.bots]
        )
        apis = {
            bot.name: TelegramBotApi(secrets.read(bot.token_pass_entry))
            for bot in settings.bots
        }
        connections = ConnectionFactory(
            settings.amqp, secrets.read(settings.amqp.password_pass_entry)
        )
    except (SettingsError, GatewayLockedError) as error:
        raise SystemExit(f"tg-gateway: {error}") from None

    handover = HandoverBoard(
        settings.chats, ChatStateStore(state_dir / "chats"), rights=apis
    )
    stop = threading.Event()

    def request_stop(signum: int, _frame: FrameType | None) -> None:
        logger.info("сигнал %s — останавливаюсь", signum)
        stop.set()

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)

    senders: dict[str, IMessageSender] = dict(apis)
    threads = [
        threading.Thread(
            target=InboundWorker(
                bot=name,
                api=api,
                connections=connections,
                exchange=settings.amqp.inbound_exchange,
                offset_file=state_dir / name / "offset",
                initial_offset_file=initial.get(name),
                handover=handover,
                publish_private=settings.publish_private_chats,
                stop=stop,
            ).run,
            name=f"in-{name}",
            daemon=True,
        )
        for name, api in apis.items()
    ]
    threads.append(
        threading.Thread(
            target=OutboundWorker(
                senders=senders,
                chats={chat.chat_id: chat for chat in settings.chats},
                chat_senders=handover,
                connections=connections,
                queue=settings.amqp.outbound_queue,
                failed_exchange=settings.amqp.failed_exchange,
                stop=stop,
            ).run,
            name="out",
            daemon=True,
        )
    )
    logger.info("шлюз запущен: боты %s, vhost %s", ", ".join(apis), settings.amqp.vhost)
    for thread in threads:
        thread.start()
    while not stop.is_set():
        if not all(thread.is_alive() for thread in threads):
            # Потоки ловят любые сбои сами; умер — значит что-то непредвиденное: пусть поднимет launchd
            logger.error("поток шлюза завершился — выхожу, перезапуск за launchd")
            raise SystemExit(1)
        stop.wait(JOIN_SECONDS)
    logger.info("шлюз остановлен")


if __name__ == "__main__":
    main()
