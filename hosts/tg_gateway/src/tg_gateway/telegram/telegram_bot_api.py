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


class TelegramBotApi:
    """Bot API одного бота: getUpdates и sendMessage. Токен живёт только в URL запроса."""

    def __init__(self, token: str, api_base: str = API_BASE) -> None:
        self._url = f"{api_base}/bot{token}/"

    def get_updates(
        self, offset: int | None, timeout_seconds: int
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"timeout": timeout_seconds}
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
