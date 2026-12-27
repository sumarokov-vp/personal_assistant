import json
import urllib.error
import urllib.request
from typing import Any

from tg_gateway.telegram.telegram_api_error import TelegramApiError
from tg_gateway.telegram.telegram_network_error import TelegramNetworkError

API_BASE = "https://api.telegram.org"
# Запас сокета сверх long polling: Telegram держит getUpdates до `timeout` секунд
SOCKET_MARGIN_SECONDS = 15.0
SEND_TIMEOUT_SECONDS = 30.0
# Проверка прав идёт под общим замком передачи чатов — ждать её долго нельзя
RIGHTS_TIMEOUT_SECONDS = 10.0


class TelegramBotApi:
    """Bot API одного бота: getUpdates, sendMessage и его права в чате.

    Токен живёт только в URL запроса.
    """

    def __init__(self, token: str, api_base: str = API_BASE) -> None:
        self._url = f"{api_base}/bot{token}/"
        self._bot_id = token.partition(":")[0]

    def get_updates(
        self, offset: int | None, timeout_seconds: int
    ) -> list[dict[str, Any]]:
        # Пустой allowed_updates — набор по умолчанию (с my_chat_member). Без него Telegram
        # помнит настройку прежнего читателя бота, и my_chat_member может не прийти
        params: dict[str, Any] = {"timeout": timeout_seconds, "allowed_updates": []}
        if offset is not None:
            params["offset"] = offset
        result = self._call(
            "getUpdates", params, timeout_seconds + SOCKET_MARGIN_SECONDS
        )
        if not isinstance(result, list):
            raise TelegramNetworkError("getUpdates: result не список")
        return result

    def send_message(self, params: dict[str, Any]) -> dict[str, Any]:
        result = self._call("sendMessage", params, SEND_TIMEOUT_SECONDS)
        if not isinstance(result, dict):
            raise TelegramNetworkError("sendMessage: result не объект")
        return result

    def can_read_all_messages(self) -> bool:
        """privacy mode выключен: бот видит все сообщения групп, а не только обращённые к нему."""
        result = self._call("getMe", {}, RIGHTS_TIMEOUT_SECONDS)
        return isinstance(result, dict) and bool(
            result.get("can_read_all_group_messages")
        )

    def status_in(self, chat_id: int) -> str | None:
        """Статус самого бота в чате; None — Telegram его не сказал."""
        try:
            result = self._call(
                "getChatMember",
                {"chat_id": chat_id, "user_id": int(self._bot_id)},
                RIGHTS_TIMEOUT_SECONDS,
            )
        except TelegramApiError as error:
            if error.status in (400, 403):
                return None
            raise
        return result.get("status") if isinstance(result, dict) else None

    def _call(self, method: str, params: dict[str, Any], timeout: float) -> Any:
        request = urllib.request.Request(  # noqa: S310 — схема фиксирована: https://api.telegram.org
            self._url + method,
            data=json.dumps(params).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
                body = response.read()
        except urllib.error.HTTPError as error:
            raise self._api_error(error.code, error.read()) from None
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            # from None: исходное исключение urllib может нести URL с токеном
            raise TelegramNetworkError(f"{method}: {type(error).__name__}") from None
        try:
            payload = json.loads(body)
        except ValueError:
            raise TelegramNetworkError(f"{method}: ответ не JSON") from None
        if not payload.get("ok"):
            raise self._api_error(int(payload.get("error_code") or 0), body)
        return payload.get("result")

    @staticmethod
    def _api_error(status: int, body: bytes) -> TelegramApiError:
        description = ""
        retry_after: float | None = None
        try:
            payload = json.loads(body)
        except ValueError:
            payload = {}
        if isinstance(payload, dict):
            description = str(payload.get("description") or "")
            parameters = payload.get("parameters") or {}
            if (
                isinstance(parameters, dict)
                and parameters.get("retry_after") is not None
            ):
                retry_after = float(parameters["retry_after"])
        return TelegramApiError(status, description, retry_after)
