from typing import Any, Protocol


class IUpdatesSource(Protocol):
    def get_updates(
        self, offset: int | None, timeout_seconds: int
    ) -> list[dict[str, Any]]: ...
