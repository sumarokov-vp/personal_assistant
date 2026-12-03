from typing import Protocol


class IOffsetStore(Protocol):
    def load(self) -> int | None: ...

    def save(self, offset: int) -> None: ...
