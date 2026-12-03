from typing import Protocol


class IUpdatePublisher(Protocol):
    def publish(self, routing_key: str, body: bytes) -> None:
        """Вернулся — брокер подтвердил приём; иначе исключение."""
        ...
