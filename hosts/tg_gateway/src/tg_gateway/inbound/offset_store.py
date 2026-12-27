import logging
from pathlib import Path

from tg_gateway.atomic_file import write_atomically

logger = logging.getLogger("tg_gateway")


class OffsetStore:
    """Следующий offset getUpdates бота в файле состояния — число строкой, как у agent-chat.

    Файла состояния нет — стартовый offset берётся из initial_file (offset agent-chat при
    переключении); нет и его — None: Telegram отдаст всё неподтверждённое.
    """

    def __init__(self, file: Path, initial_file: Path | None = None) -> None:
        self._file = file
        self._initial_file = initial_file

    def load(self) -> int | None:
        if self._file.exists():
            return self._parse(self._file)
        if self._initial_file is None:
            return None
        if not self._initial_file.exists():
            logger.warning(
                "стартового offset нет: %s — читаю с неподтверждённого",
                self._initial_file,
            )
            return None
        offset = self._parse(self._initial_file)
        logger.info("стартовый offset %s из %s", offset, self._initial_file)
        return offset

    def save(self, offset: int) -> None:
        write_atomically(self._file, f"{offset}\n")

    @staticmethod
    def _parse(file: Path) -> int | None:
        text = file.read_text().strip()
        return int(text) if text else None
