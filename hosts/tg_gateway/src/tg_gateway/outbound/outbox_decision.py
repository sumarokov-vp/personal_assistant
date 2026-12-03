from dataclasses import dataclass


@dataclass(frozen=True)
class OutboxDecision:
    """Что сделать с сообщением tg.out: ack, либо вернуть в очередь и выждать delay_seconds."""

    ack: bool
    delay_seconds: float = 0.0

    @classmethod
    def acknowledge(cls) -> "OutboxDecision":
        return cls(ack=True)

    @classmethod
    def requeue(cls, delay_seconds: float) -> "OutboxDecision":
        return cls(ack=False, delay_seconds=delay_seconds)
