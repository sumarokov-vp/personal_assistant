from typing import Any

import pika
from pika.adapters.blocking_connection import BlockingChannel

JSON = "application/json"
PERSISTENT = pika.DeliveryMode.Persistent


class ConfirmedPublisher:
    """Публикация в канал с publisher confirms: вернулся вызов — брокер подтвердил приём.

    Nack брокера или обрыв — исключение pika; вызывающий не считает сообщение доставленным.
    """

    def __init__(self, channel: BlockingChannel) -> None:
        channel.confirm_delivery()
        self._channel = channel

    def publish(
        self,
        exchange: str,
        routing_key: str,
        body: bytes,
        headers: dict[str, Any] | None = None,
    ) -> None:
        self._channel.basic_publish(
            exchange=exchange,
            routing_key=routing_key,
            body=body,
            properties=pika.BasicProperties(
                content_type=JSON,
                delivery_mode=PERSISTENT,
                headers=headers,
            ),
        )
