from tg_gateway.amqp.confirmed_publisher import ConfirmedPublisher


class ExchangeFailedPublisher:
    """IFailedPublisher поверх ConfirmedPublisher: fanout-exchange tg.out.failed."""

    def __init__(self, publisher: ConfirmedPublisher, exchange: str) -> None:
        self._publisher = publisher
        self._exchange = exchange

    def publish(self, body: bytes) -> None:
        self._publisher.publish(self._exchange, "", body)
