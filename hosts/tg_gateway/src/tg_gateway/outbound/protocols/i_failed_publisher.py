from typing import Protocol


class IFailedPublisher(Protocol):
    def publish(self, body: bytes) -> None:
        """Вернулся — брокер подтвердил приём в tg.out.failed; иначе исключение."""
        ...
