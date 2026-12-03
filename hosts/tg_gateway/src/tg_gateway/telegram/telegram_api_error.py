class TelegramApiError(Exception):
    """Telegram ответил отказом: HTTP-код, описание из ответа и retry_after для 429.

    Текст — только код и описание: URL запроса содержит токен и в сообщение не попадает.
    """

    def __init__(
        self, status: int, description: str, retry_after: float | None = None
    ) -> None:
        super().__init__(f"Telegram {status}: {description}")
        self.status = status
        self.description = description
        self.retry_after = retry_after
