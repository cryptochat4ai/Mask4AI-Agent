"""The doorbell of the agent: `python -m agent.doorbell`, a service of its Sprite.

The Sprite sleeps, and a request from outside wakes it. So the agent asks CryptoChat4AI for notifications, as a phone
does, and gives the address of this little server. When somebody writes to the agent, the notification wakes the Sprite
and rings here, and the agent looks at the chat at once instead of at its next check.

It is the only address of the Sprite that is open to everyone, so it does very little: whoever knows the secret code in
the address can make the agent look at its own chat, and that is all.
"""

import json
import logging
import subprocess
import time
from collections.abc import Callable
from hmac import compare_digest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from secrets import token_urlsafe
from urllib.parse import urlsplit

from . import private_file
from .folder import agent_folder

log = logging.getLogger(__name__)

# The names that deploy/sprite/install.sh gives to this service and to the automation that starts the agent
SERVICE, PORT = "doorbell", 8090
AUTOMATION = "check-chat"

_FILE = "doorbell.json"
_LONGEST_NOTIFICATION = 10_000  # bytes: they are much shorter


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    folder = agent_folder()
    if not address(folder):
        private_file.write(folder / _FILE, {"address": f"{_public_address()}/{token_urlsafe(32)}"})
    listen(urlsplit(address(folder)).path, start_agent, PORT).serve_forever()


def address(folder: Path) -> str | None:
    """Where to ring, with the secret code, or None if the agent has no doorbell."""
    file = folder / _FILE
    return private_file.read(file)["address"] if file.exists() else None


def listen(secret_path: str, ring: Callable[[], bool], port: int) -> ThreadingHTTPServer:
    """A server that calls `ring` for every notification that comes to `secret_path`, and for nothing else."""

    class Handler(BaseHTTPRequestHandler):
        server_version, sys_version = "Mask4AI-Agent", ""
        timeout = 10  # seconds, for whoever connects and then says nothing

        def do_POST(self):
            # A notification says who wrote, never what, and nobody has the key to open it: it is read and thrown away
            size = int(self.headers["Content-Length"] or 0)
            if 0 < size <= _LONGEST_NOTIFICATION:
                self.rfile.read(size)
            status = 404
            if compare_digest(self.path.encode(), secret_path.encode()):
                # The answer waits until the agent has started, because an open request keeps the Sprite awake
                status = 201 if ring() else 503
            self.send_response(status)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *_):
            pass  # it would write the secret code

    return ThreadingHTTPServer(("0.0.0.0", port), Handler)


def start_agent(pause: float = 5) -> bool:
    """Run now the automation that looks at the chat.

    The Sprite refuses while the agent is at work. That is fine in a conversation, where the agent looks at the chat
    every 2 seconds; but it could be about to leave, so after a pause there is a second try. If the agent is at work
    then too, it has looked at the chat since the bell rang.
    """
    for wait in (0, pause):
        time.sleep(wait)
        run = _sprite_env("automation", "run", AUTOMATION)
        if run.returncode == 0:
            log.info("the bell rang: the agent looks at the chat")
            return True
    if "automation_running" in run.stderr:
        log.info("the bell rang: the agent is already in the chat")
        return True
    log.error("the bell rang, but the agent does not start: %s", run.stderr.strip())
    return False


def _public_address() -> str:
    service = _sprite_env("services", "get", SERVICE)
    service.check_returncode()
    return json.loads(service.stdout)["service"]["public_url"].rstrip("/")


def _sprite_env(*command: str) -> subprocess.CompletedProcess:
    """A command of the Sprite's own tool."""
    return subprocess.run(["sprite-env", *command], capture_output=True, text=True, timeout=30)


if __name__ == "__main__":
    main()
