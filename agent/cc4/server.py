"""Calls to the CryptoChat4AI server, logged in as the agent."""

import json
import logging
import platform
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from http.cookies import SimpleCookie
from urllib.parse import urlencode, urlsplit

from .account import Account, SessionOnly

log = logging.getLogger(__name__)

_SESSION_COOKIE = "cc4s"
_USER_AGENT = f"Mask4AI-Agent ({platform.system()})"
_TIMEOUT = 40  # seconds


class Unreachable(Exception):
    """No answer, or a server too busy to give one: worth another try later."""


class Refused(Exception):
    """The server says no, and would say it again."""

    def __init__(self, status: int, reason: str):
        super().__init__(f"{status} {reason}")
        self.status = status


class Server:
    def __init__(self, account: Account | SessionOnly):
        self._account = account
        address = urlsplit(account.site)
        if address.scheme == "https":
            self._connection = HTTPSConnection(address.netloc, timeout=_TIMEOUT)
        elif address.scheme == "http" and address.hostname in ("localhost", "127.0.0.1"):  # for tests
            self._connection = HTTPConnection(address.netloc, timeout=_TIMEOUT)
        else:
            raise ValueError(f"{account.site} is not an https address")

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self._connection.close()

    def get(self, path: str, **query: object):
        return self._call("GET", f"{path}?{urlencode(query)}" if query else path)

    def post(self, path: str, body: dict):
        return self._call("POST", path, body)

    def _call(self, method: str, path: str, body: dict | None = None):
        try:
            return self._exchange(method, path, body)
        except Refused as refusal:
            if refusal.status != 401 or isinstance(self._account, SessionOnly):
                raise
        self._log_in()  # a session lasts 7 days
        return self._exchange(method, path, body)

    def _log_in(self) -> None:
        """Log in with the passkey. The old session goes along with the request, so the server replaces it: the agent
        always counts as one device."""
        begin = self._exchange("POST", "/api/login/begin", {})
        answer = self._account.sign_login(json.loads(begin["options"]))
        self._exchange("POST", "/api/login/finish", {"flow_id": begin["flow_id"], "credential": answer})
        log.info("logged in with the passkey")

    def _exchange(self, method: str, path: str, body: dict | None):
        """One request and its answer. Redirects are not followed: the session must not travel to other addresses."""
        headers = {"User-Agent": _USER_AGENT, "Accept": "application/json"}
        if self._account.session:
            headers["Cookie"] = f"{_SESSION_COOKIE}={self._account.session}"
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"

        status, cookies, answer = self._send(method, path, data, headers)
        if status == 429 or status >= 500:
            raise Unreachable(f"{status} on {method} {_without_query(path)}")
        if status != 200:
            raise Refused(status, _reason(answer))
        for cookie in cookies:
            if session := SimpleCookie(cookie).get(_SESSION_COOKIE):
                self._account.session = session.value
        return answer

    def _send(self, method: str, path: str, data: bytes | None, headers: dict) -> tuple[int, list[str], object]:
        """The connection stays open from one GET to the next, but the server may have closed it in the meantime: a GET
        can safely be asked again. A POST could act twice, so it gets a new connection and only one try."""
        if method == "GET":
            try:
                return self._send_once(method, path, data, headers)
            except Unreachable:
                pass
        self._connection.close()
        return self._send_once(method, path, data, headers)

    def _send_once(self, method: str, path: str, data: bytes | None, headers: dict) -> tuple[int, list[str], object]:
        try:
            self._connection.request(method, path, data, headers)
            response = self._connection.getresponse()
            return response.status, response.headers.get_all("Set-Cookie") or [], _json(response.read())
        except (HTTPException, OSError) as reason:
            self._connection.close()
            raise Unreachable(f"{type(reason).__name__} on {method} {_without_query(path)}") from reason


def _json(raw: bytes) -> object:
    try:
        return json.loads(raw)
    except ValueError:
        return None


def _reason(answer: object) -> str:
    """Why the server said no. Only plain text: a longer answer can hold codes that must not end up in a log."""
    detail = answer.get("detail") if isinstance(answer, dict) else None
    if isinstance(detail, dict):
        detail = detail.get("error")
    return detail if isinstance(detail, str) else ""


def _without_query(path: str) -> str:
    return path.partition("?")[0]
