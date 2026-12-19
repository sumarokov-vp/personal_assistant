from contextlib import AbstractContextManager
from types import TracebackType


class GuardedEntry[T]:
    def __init__(
        self, guard: AbstractContextManager[object], target: AbstractContextManager[T]
    ) -> None:
        self._guard = guard
        self._target = target

    def __enter__(self) -> T:
        with self._guard:
            return self._target.__enter__()

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> bool | None:
        return self._target.__exit__(exc_type, exc, traceback)
