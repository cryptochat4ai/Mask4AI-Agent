"""What the agent remembers from one run to the next: no secrets, and nothing of what the messages say."""

import hashlib
import time
from pathlib import Path

from .. import private_file

_DAY = 24 * 60 * 60  # seconds


class Memory:
    def __init__(self, path: Path):
        stored = private_file.read(path) if path.exists() else {}
        self._path = path
        self.last_id: int = stored.get("last_id", 0)  # up to here, the chat has been read
        self.owner: dict | None = stored.get("owner")  # name and public key, noted at the first meeting
        self.review: bool = stored.get("review", True)  # ask the owner before Claude sees anything
        self._seen: dict[str, float] = stored.get("seen", {})  # fingerprint of a message -> when it was written

    def save(self) -> None:
        kept = {"last_id": self.last_id, "owner": self.owner, "review": self.review, "seen": self._seen}
        private_file.write(self._path, kept)

    def first_time(self, sealed: bytes, written: float) -> bool:
        """False for a message already seen, or written more than a day ago.

        Whoever controls the server cannot write an order, but could put an old one back in the chat. So an order
        counts only once and only for a day, and after that day its fingerprint can be forgotten too.
        """
        now = time.time()
        fingerprint = hashlib.blake2b(sealed, digest_size=16).hexdigest()
        if abs(now - written) > _DAY or fingerprint in self._seen:
            return False
        self._seen = {old: when for old, when in self._seen.items() if now - when <= _DAY}
        self._seen[fingerprint] = written
        return True
