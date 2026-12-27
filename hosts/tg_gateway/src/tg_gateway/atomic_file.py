import os
from pathlib import Path


def write_atomically(file: Path, text: str) -> None:
    """tmp + fsync + rename: обрыв посреди записи не оставит битый файл."""
    file.parent.mkdir(parents=True, exist_ok=True)
    tmp = file.with_name(file.name + ".tmp")
    with tmp.open("w") as handle:
        handle.write(text)
        handle.flush()
        os.fsync(handle.fileno())
    tmp.replace(file)
