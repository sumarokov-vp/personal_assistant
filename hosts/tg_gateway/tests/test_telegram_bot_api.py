from typing import Any

import pytest

from tg_gateway.telegram.telegram_api_error import TelegramApiError
from tg_gateway.telegram.telegram_bot_api import TelegramBotApi


class RecordingApi(TelegramBotApi):
    def __init__(self, result: Any) -> None:
        super().__init__("42:token")
        self.result = result
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def _call(self, method: str, params: dict[str, Any], timeout: float) -> Any:
        self.calls.append((method, params))
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def test_get_updates_resets_allowed_updates_of_previous_reader():
    api = RecordingApi([])

    api.get_updates(None, 25)
    api.get_updates(7, 25)

    assert [params["allowed_updates"] for _, params in api.calls] == [[], []]


def test_own_status_asked_by_id_from_token():
    api = RecordingApi({"status": "administrator"})

    assert api.status_in(-5) == "administrator"
    assert api.calls == [("getChatMember", {"chat_id": -5, "user_id": 42})]


def test_status_unknown_when_telegram_refuses_but_failure_is_raised():
    assert RecordingApi(TelegramApiError(400, "chat not found")).status_in(-5) is None
    with pytest.raises(TelegramApiError):
        RecordingApi(TelegramApiError(429, "Too Many Requests", 3)).status_in(-5)
