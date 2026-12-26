"""One agent at a time for each account: two of them would answer the same message."""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import IO

try:
    import fcntl

    def _lock(file: IO) -> None:
        fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)

except ImportError:  # Windows
    import msvcrt

    def _lock(file: IO) -> None:
        file.seek(0)
        msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)


@contextmanager
def only_one(path: Path) -> Iterator[bool]:
    """Whether no other agent is using this lock file. The system frees it when the agent ends, even in a crash."""
    with open(path, "a+") as file:
        try:
            _lock(file)
        except OSError:
            yield False
        else:
            yield True
