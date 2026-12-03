from pathlib import Path
from typing import Any

import yaml

from tg_gateway.settings.amqp_settings import AmqpSettings
from tg_gateway.settings.bot_settings import BotSettings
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


class SettingsLoader:
    """yaml настроек → GatewaySettings. Секретов в файле нет: токены и пароль — путями в pass."""

    def load(self, path: Path) -> GatewaySettings:
        try:
            raw = yaml.safe_load(path.read_text())
        except OSError as error:
            raise SettingsError(f"{path}: не читается ({error.strerror})") from error
        if not isinstance(raw, dict):
            raise SettingsError(f"{path}: ожидается словарь с ключами bots и amqp")
        return GatewaySettings(
            bots=self._bots(path, raw.get("bots")),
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
