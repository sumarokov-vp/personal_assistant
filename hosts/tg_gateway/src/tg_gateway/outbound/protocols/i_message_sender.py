from typing import Any, Protocol


class IMessageSender(Protocol):
    def send_message(self, params: dict[str, Any]) -> dict[str, Any]: ...
