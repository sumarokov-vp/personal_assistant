import logging
import os
from pathlib import Path

logger = logging.getLogger("tg_gateway")


class OffsetStore:
    """Следующий offset getUpdates бота в файле состояния — число строкой, как у agent-chat.

    Файла состояния нет — стартовый offset берётся из initial_file (offset agent-chat при
    переключении); нет и его — None: Telegram отдаст всё неподтверждённое.
    Запись атомарна (tmp + fsync + rename): обрыв посреди записи не оставит битый файл.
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
        self._file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._file.with_name(self._file.name + ".tmp")
        with tmp.open("w") as handle:
            handle.write(f"{offset}\n")
            handle.flush()
            os.fsync(handle.fileno())
        tmp.replace(self._file)

    @staticmethod
    def _parse(file: Path) -> int | None:
        text = file.read_text().strip()
        return int(text) if text else None
