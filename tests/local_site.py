"""A web server on this computer, for the tests."""

import json
import threading
from contextlib import suppress
from http.client import HTTPMessage
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

Answer = tuple[int, object, dict[str, str]]  # status, JSON, headers


class LocalSite:
    def __init__(self):
        self.requests: list[str] = []
        self.answer_next: tuple[int, object] | None = None  # instead of the real answer
        self.drop_next = 0  # connections to cut without an answer
        site = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_GET(self):
                site._serve(self)

            do_POST = do_GET

            def log_message(self, *_):
                pass

        self._http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._http.daemon_threads = True
        self.site = f"http://127.0.0.1:{self._http.server_port}"
        threading.Thread(target=self._http.serve_forever, args=[0.01], daemon=True).start()

    def close(self) -> None:
        self._http.shutdown()
        self._http.server_close()

    def answer(self, method: str, path: str, query: dict[str, str], body: object, headers: HTTPMessage) -> Answer:
        raise NotImplementedError

    def _serve(self, request: BaseHTTPRequestHandler) -> None:
        body = json.loads(request.rfile.read(int(request.headers.get("Content-Length") or 0)) or b"null")
        self.requests.append(f"{request.command} {request.path}")
        if self.drop_next:
            self.drop_next -= 1
            request.close_connection = True
            return
        if self.answer_next:
            (status, content), headers = self.answer_next, {}
            self.answer_next = None
        else:
            url = urlsplit(request.path)
            query = {name: values[0] for name, values in parse_qs(url.query).items()}
            status, content, headers = self.answer(request.command, url.path, query, body, request.headers)
        raw = json.dumps(content).encode()
        with suppress(ConnectionError):
            request.send_response(status)
            for name, value in {**headers, "Content-Type": "application/json", "Content-Length": len(raw)}.items():
                request.send_header(name, value)
            request.end_headers()
            request.wfile.write(raw)
