import json
import logging
from pathlib import Path

from tg_gateway.atomic_file import write_atomically
from tg_gateway.handover.chat_state import ChatState

logger = logging.getLogger("tg_gateway")


class ChatStateStore:
    """Состояние передачи чата в `<каталог>/<chat_id>.json`."""

    def __init__(self, directory: Path) -> None:
        self._directory = directory

    def load(self, chat_id: int) -> ChatState | None:
        file = self._file(chat_id)
        if not file.exists():
            return None
        try:
            return ChatState.from_json(json.loads(file.read_text()))
        except (ValueError, KeyError, TypeError, AttributeError) as error:
            logger.error(
                "чат %s: состояние %s не разобрать (%s) — начинаю с чистого листа",
                chat_id,
                file,
                type(error).__name__,
            )
            return None

    def save(self, chat_id: int, state: ChatState) -> None:
        write_atomically(self._file(chat_id), json.dumps(state.to_json()) + "\n")

    def _file(self, chat_id: int) -> Path:
        return self._directory / f"{chat_id}.json"
