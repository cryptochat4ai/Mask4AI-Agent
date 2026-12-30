"""The demo page: `python -m demo.page`, then http://localhost:8080.

Everybody can try the agent there, without an account, on the emails of `emails.toml`. The page shows the two sides of
the conversation next to each other: what the owner reads, and what Claude sees.

On the Sprite of an agent, `deploy/sprite/page.sh` opens it to the internet. On a computer without an agent it works
too, with recorded answers to the ready-made questions.

It writes nothing about its visitors, neither who they are nor what they ask: only how many questions Claude has
answered, and what they cost.
"""

import json
import logging
import sys
from contextlib import suppress
from datetime import timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import BoundedSemaphore

from agent.folder import agent_folder
from agent.words import language_of

from . import READY
from .visit import Budget, Engine, Visits, on_the_page, record

log = logging.getLogger(__name__)

PORT = 8080
DAILY = 0.10  # dollars for Claude in a day, for all the visitors together
LONGEST = 1_000  # bytes in a question: the page lets write 300 characters
_AT_ONCE = 8  # questions: the gateway of Fly.io refuses more than 12 requests together
_PATIENCE = 30  # seconds that a question can wait for its turn
_LARGEST = 4_000  # bytes that a visitor can send

_WEB = Path(__file__).with_name("web")
_KINDS = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript",
    ".webp": "image/webp",
}
_HEADERS = {
    # Only what comes from this server: whatever an answer contains, the browser will not run it
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
    "img-src 'self' data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Robots-Tag": "noindex",
    "Cache-Control": "no-cache",
}


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx2").setLevel(logging.WARNING)
    folder = agent_folder()
    visits = Visits(Engine(folder / "account.json"), Budget(folder / "page.json", DAILY))
    address = sys.argv[1] if len(sys.argv) > 1 else "127.0.0.1"
    server = listen(visits, address, PORT)
    print(f"The page is at http://localhost:{PORT}", flush=True)
    server.serve_forever()


def listen(visits: Visits, address: str, port: int) -> ThreadingHTTPServer:
    contents = _contents()
    turns = BoundedSemaphore(_AT_ONCE)

    class Handler(BaseHTTPRequestHandler):
        server_version, sys_version = "Mask4AI-Agent", ""
        timeout = 20  # seconds, for whoever connects and then says nothing

        def do_GET(self):
            path = self.path.partition("?")[0]
            if path in contents:
                self._answer(200, *contents[path])
            else:
                self._answer(404)

        do_HEAD = do_GET

        def do_POST(self):
            said = self._said()
            if self.path not in ("/ask", "/end"):
                self._answer(404)
            elif said is None:
                self._answer(400)
            elif self.path == "/end":
                visits.end(said["conversation"])
                self._answer(204)
            else:
                self._ask(**said)

        def _said(self) -> dict | None:
            """What the visitor sends, or None if it is not what the page sends."""
            try:
                size = int(self.headers["Content-Length"] or 0)
                text = self.rfile.read(size) if 0 < size <= _LARGEST else b""
                if self.headers.get_content_type() != "application/json":
                    return None  # another site could send a form here, but not JSON
                said = json.loads(text)
                request, code = said.get("request", "").strip(), said.get("conversation")
                # The emails arrived «today» where the visitor is
                zone = timezone(timedelta(minutes=said.get("offset", 0)))
                if len(request.encode()) > LONGEST or not isinstance(code, str | None):
                    return None
                return {"request": request, "conversation": code, "zone": zone}
            except (AttributeError, OverflowError, RecursionError, TypeError, ValueError):
                return None

        def _ask(self, request: str, conversation: str | None, zone: timezone) -> None:
            """The answer comes in steps, one line of JSON for each."""
            if not request:
                return self._answer(400)
            self._start(200, "application/x-ndjson")
            code, visit = visits.conversation(conversation, zone)
            self._tell({"conversation": code})
            if not turns.acquire(timeout=_PATIENCE):
                return self._tell({"you": ["Many people are asking now: try again in a minute."]})
            try:
                visit.ask(request, self._tell)
            finally:
                turns.release()

        def _tell(self, step: dict) -> None:
            with suppress(OSError):  # the visitor may have left
                self.wfile.write(json.dumps(step, ensure_ascii=False).encode() + b"\n")

        def _answer(self, status: int, content: bytes = b"", kind: str = "text/plain") -> None:
            self._start(status, kind, len(content))
            if self.command != "HEAD":
                self.wfile.write(content)

        def _start(self, status: int, kind: str, size: int | None = None) -> None:
            self.send_response(status)
            for name, value in {**_HEADERS, "Content-Type": kind}.items():
                self.send_header(name, value)
            if size is not None:
                self.send_header("Content-Length", str(size))
            self.end_headers()

        def log_message(self, *_):
            pass

    class Server(ThreadingHTTPServer):
        request_queue_size = 64  # connections that can wait: a page alone opens four

        def handle_error(self, request, client_address):
            log.warning("a request ended badly: %s", sys.exc_info()[0].__name__)  # not from where it came

    return Server((address, port), Handler)


def _contents() -> dict[str, tuple[bytes, str]]:
    """All that there is to read on this server."""
    files = {f"/{file.name}": (file.read_bytes(), _KINDS[file.suffix]) for file in _WEB.iterdir()}
    labels, emails, _ = record("")
    inbox = {
        "emails": [on_the_page(labels, email) for email in emails],
        "questions": [{"text": text, "language": language_of(text)} for text in READY],
    }
    files["/"] = files.pop("/index.html")
    files["/inbox"] = json.dumps(inbox, ensure_ascii=False).encode(), "application/json"
    return files


if __name__ == "__main__":
    main()
