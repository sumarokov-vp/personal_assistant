from pathlib import Path
from typing import Any

import yaml

from tg_gateway.settings.amqp_settings import AmqpSettings
from tg_gateway.settings.bot_settings import BotSettings
from tg_gateway.settings.chat_settings import ChatSettings
from tg_gateway.settings.gateway_settings import GatewaySettings
from tg_gateway.settings.settings_error import SettingsError

AMQP_DEFAULTS: dict[str, Any] = {
    "host": "127.0.0.1",
    "port": 5672,
    "vhost": "tg",
    "user": "tg-gateway",
    "password_pass_entry": "work/local/rabbitmq/tg/tg-gateway",
    "inbound_exchange": "tg",
    "outbound_queue": "tg.out",
    "failed_exchange": "tg.out.failed",
}

PRIVATE_CHATS_DROP = "drop"
PRIVATE_CHATS_PUBLISH = "publish"


class SettingsLoader:
    """yaml настроек → GatewaySettings. Секретов в файле нет: токены и пароль — путями в pass."""

    def load(self, path: Path) -> GatewaySettings:
        try:
            raw = yaml.safe_load(path.read_text())
        except OSError as error:
            raise SettingsError(f"{path}: не читается ({error.strerror})") from error
        if not isinstance(raw, dict):
            raise SettingsError(
                f"{path}: ожидается словарь с ключами bots, chats и amqp"
            )
        bots = self._bots(path, raw.get("bots"))
        return GatewaySettings(
            bots=bots,
            chats=self._chats(path, raw.get("chats"), {bot.name for bot in bots}),
            publish_private_chats=self._publish_private(path, raw.get("private_chats")),
            amqp=self._amqp(path, raw.get("amqp") or {}),
        )

    def _bots(self, path: Path, raw: object) -> tuple[BotSettings, ...]:
        if not isinstance(raw, list) or not raw:
            raise SettingsError(f"{path}: bots — непустой список")
        bots: list[BotSettings] = []
        for item in raw:
            if not isinstance(item, dict):
                raise SettingsError(
                    f"{path}: элемент bots — словарь name/token_pass_entry"
                )
            name = str(item.get("name") or "").strip()
            entry = str(item.get("token_pass_entry") or "").strip()
            if not name or not entry:
                raise SettingsError(
                    f"{path}: у бота обязательны name и token_pass_entry"
                )
            if "." in name:
                raise SettingsError(
                    f"{path}: имя бота {name!r} с точкой сломает ключ маршрута"
                )
            bots.append(BotSettings(name=name, token_pass_entry=entry))
        names = [bot.name for bot in bots]
        if len(set(names)) != len(names):
            raise SettingsError(f"{path}: имена ботов повторяются")
        return tuple(bots)

    def _chats(
        self, path: Path, raw: object, known_bots: set[str]
    ) -> tuple[ChatSettings, ...]:
        if raw is None:
            return ()
        if not isinstance(raw, list):
            raise SettingsError(f"{path}: chats — список")
        chats = [self._chat(path, item, known_bots) for item in raw]
        ids = [chat.chat_id for chat in chats]
        if len(set(ids)) != len(ids):
            raise SettingsError(f"{path}: chat_id в chats повторяются")
        return tuple(chats)

    def _chat(self, path: Path, raw: object, known_bots: set[str]) -> ChatSettings:
        if not isinstance(raw, dict):
            raise SettingsError(
                f"{path}: элемент chats — словарь chat_id/accounts/bots"
            )
        chat_id = raw.get("chat_id")
        if isinstance(chat_id, bool) or not isinstance(chat_id, int):
            raise SettingsError(f"{path}: chat_id чата — число, а не {chat_id!r}")
        if chat_id >= 0:
            raise SettingsError(
                f"{path}: chat_id {chat_id} — не группа и не канал: личку разрешить нельзя"
            )
        accounts = self._names(path, chat_id, "accounts", raw.get("accounts"))
        bots = self._names(path, chat_id, "bots", raw.get("bots"))
        if not bots:
            raise SettingsError(f"{path}: чат {chat_id}: bots — непустой список")
        unknown = [bot for bot in bots if bot not in known_bots]
        if unknown:
            raise SettingsError(
                f"{path}: чат {chat_id}: неизвестные боты: {', '.join(unknown)}"
            )
        if len(set(bots)) != len(bots):
            raise SettingsError(f"{path}: чат {chat_id}: боты повторяются")
        return ChatSettings(chat_id=chat_id, accounts=accounts, bots=bots)

    @staticmethod
    def _names(path: Path, chat_id: int, key: str, raw: object) -> tuple[str, ...]:
        if not isinstance(raw, list) or not all(
            isinstance(item, str) and item for item in raw
        ):
            raise SettingsError(f"{path}: чат {chat_id}: {key} — список строк")
        return tuple(raw)

    @staticmethod
    def _publish_private(path: Path, raw: object) -> bool:
        if raw not in (None, PRIVATE_CHATS_DROP, PRIVATE_CHATS_PUBLISH):
            raise SettingsError(
                f"{path}: private_chats — {PRIVATE_CHATS_DROP} или {PRIVATE_CHATS_PUBLISH}"
            )
        return raw == PRIVATE_CHATS_PUBLISH

    def _amqp(self, path: Path, raw: object) -> AmqpSettings:
        if not isinstance(raw, dict):
            raise SettingsError(f"{path}: amqp — словарь")
        merged = {
            **AMQP_DEFAULTS,
            **{key: value for key, value in raw.items() if value is not None},
        }
        unknown = set(merged) - set(AMQP_DEFAULTS)
        if unknown:
            raise SettingsError(
                f"{path}: неизвестные ключи amqp: {', '.join(sorted(unknown))}"
            )
        return AmqpSettings(
            host=str(merged["host"]),
            port=int(merged["port"]),
            vhost=str(merged["vhost"]),
            user=str(merged["user"]),
            password_pass_entry=str(merged["password_pass_entry"]),
            inbound_exchange=str(merged["inbound_exchange"]),
            outbound_queue=str(merged["outbound_queue"]),
            failed_exchange=str(merged["failed_exchange"]),
        )
