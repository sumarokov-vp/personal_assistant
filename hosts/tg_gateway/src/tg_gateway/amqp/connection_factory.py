import pika

from tg_gateway.settings.amqp_settings import AmqpSettings

# BlockingConnection шлёт heartbeat только внутри вызовов pika. Входящий поток между ними стоит в
# getUpdates (LONG_POLL_SECONDS + запас сокета) — heartbeat с запасом шире этого окна.
HEARTBEAT_SECONDS = 120
BLOCKED_CONNECTION_TIMEOUT_SECONDS = 300


class ConnectionFactory:
    """Соединение с брокером учёткой шлюза. Пароль — из pass при сборке, в лог не пишется."""

    def __init__(self, settings: AmqpSettings, password: str) -> None:
        self._parameters = pika.ConnectionParameters(
            host=settings.host,
            port=settings.port,
            virtual_host=settings.vhost,
            credentials=pika.PlainCredentials(settings.user, password),
            heartbeat=HEARTBEAT_SECONDS,
            blocked_connection_timeout=BLOCKED_CONNECTION_TIMEOUT_SECONDS,
            client_properties={"connection_name": "tg-gateway"},
        )

    def connect(self) -> pika.BlockingConnection:
        return pika.BlockingConnection(self._parameters)
