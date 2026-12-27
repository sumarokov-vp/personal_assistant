import fcntl
from pathlib import Path
from typing import TextIO


class GatewayLockedError(Exception):
    """Шлюз с этим каталогом состояния уже работает."""


class GatewayLock:
    """flock на всё время работы: у токена бота может быть только один читатель getUpdates.

    Замок снимает ядро вместе с процессом — после падения чистить нечего.
    """

    def __init__(self, file: Path) -> None:
        self._file = file
        self._handle: TextIO | None = None

    def acquire(self) -> None:
        self._file.parent.mkdir(parents=True, exist_ok=True)
        handle = self._file.open("a")
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            handle.close()
            raise GatewayLockedError(
                f"замок {self._file} занят — шлюз уже запущен, второй читатель getUpdates "
                "терял бы сообщения"
            ) from None
        self._handle = handle

    def release(self) -> None:
        if self._handle is not None:
            self._handle.close()
            self._handle = None
