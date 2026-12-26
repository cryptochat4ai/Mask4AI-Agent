"""Run the agent: `python -m agent`.

It looks at the chat with its owner and answers what is new. If there was something, it stays for the rest of the
conversation; otherwise it ends at once. Something has to start it every few minutes: on a Sprite, an automation.

Everything it needs is in one folder, `~/.mask4ai` (or the one in MASK4AI_FOLDER): `account.json` with its account,
`memory.json` with what it has already read, `agent.log` with what it did.
"""

import logging
import os
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

from .answers import answer
from .cc4.account import Account
from .cc4.chat import NoOwner, OwnerChat
from .cc4.memory import Memory
from .cc4.server import Refused, Server, Unreachable
from .only_one import only_one
from .private_file import NotPrivate
from .talk import talk

log = logging.getLogger(__name__)


def main() -> int:
    folder = Path(os.environ.get("MASK4AI_FOLDER") or Path.home() / ".mask4ai")
    if not (folder / "account.json").exists():
        print(f"The agent needs a CryptoChat4AI account of its own: {folder / 'account.json'} is missing.")
        return 1
    _write_log(folder / "agent.log")
    with only_one(folder / "agent.lock") as alone:
        if not alone:
            log.info("another agent is already at work")
            return 0
        try:
            account = Account(folder / "account.json")
            with Server(account) as server:
                talk(OwnerChat(server, account, Memory(folder / "memory.json")), answer)
        except (Unreachable, Refused, NoOwner, NotPrivate) as reason:
            log.error("stopped: %s: %s", type(reason).__name__, reason)
            return 1
        except Exception:
            log.exception("stopped by an unexpected problem")
            return 1
    return 0


def _write_log(path: Path) -> None:
    """A small log, on disk and on screen. It never holds the text of a message."""
    to_file = RotatingFileHandler(path, maxBytes=500_000, backupCount=1, encoding="utf-8")
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", handlers=[to_file, logging.StreamHandler()]
    )


if __name__ == "__main__":
    sys.exit(main())
