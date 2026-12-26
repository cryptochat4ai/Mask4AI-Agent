"""Small JSON files that only the agent's user can read."""

import json
import os
import stat
from pathlib import Path


class NotPrivate(Exception):
    """Other users of this machine could read the file."""


def read(path: Path) -> dict:
    # On Windows the permissions of the user's folder already do this job
    if os.name == "posix" and stat.S_IMODE(path.stat().st_mode) & 0o077:
        raise NotPrivate(f"{path} can be read by other users: chmod 600 {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def write(path: Path, data: dict) -> None:
    """Replace the file in one step: a crash leaves the old one or the new one, never half of it."""
    draft = path.with_name(path.name + ".new")
    with os.fdopen(os.open(draft, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as file:
        json.dump(data, file, indent=1)
        file.flush()
        os.fsync(file.fileno())
    os.replace(draft, path)
