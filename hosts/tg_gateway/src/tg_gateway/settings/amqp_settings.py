from dataclasses import dataclass


@dataclass(frozen=True)
class AmqpSettings:
    """Брокер и имена топологии vhost tg (их заводит deploy/rabbitmq/tg.sh)."""

    host: str
    port: int
    vhost: str
    user: str
    password_pass_entry: str
    inbound_exchange: str
    outbound_queue: str
    failed_exchange: str
