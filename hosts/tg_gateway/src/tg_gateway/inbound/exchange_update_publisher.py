from tg_gateway.amqp.confirmed_publisher import ConfirmedPublisher


class ExchangeUpdatePublisher:
    """IUpdatePublisher поверх ConfirmedPublisher: всё — в один topic-exchange (tg)."""

    def __init__(self, publisher: ConfirmedPublisher, exchange: str) -> None:
        self._publisher = publisher
        self._exchange = exchange

    def publish(self, routing_key: str, body: bytes) -> None:
        self._publisher.publish(self._exchange, routing_key, body)
