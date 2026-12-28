"""The gateway of Fly.io. It calls other services for the agent and adds their keys, which the Sprite never sees."""

import json
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.request import Request, urlopen

GATEWAY = "http://sprite.internal/v1/gateway"
_TIMEOUT = 40  # seconds
_HEADERS = {"User-Agent": "Mask4AI-Agent", "Accept": "application/json"}


class Unavailable(Exception):
    """The service does not answer, or this Sprite has no connector for it."""


class Rejected(Unavailable):
    """The service says no."""

    def __init__(self, problem: str, why: str):
        super().__init__(f"{problem}: {why}")
        self.why = why  # one word, for people who know the service


def connector(host: str) -> str:
    """The address of a service behind the gateway. After it come the same paths as in the service's own API."""
    for connection in get(f"{GATEWAY}/list")["connections"]:
        if connection["upstream_host"] == host:
            return connection["gateway_base_url"]
    raise Unavailable(f"this Sprite has no connector for {host}")


def get(address: str) -> dict:
    return _call(Request(address, headers=_HEADERS))


def post(address: str, body: dict, once: str) -> dict:
    """Ask a service to do something. However many times it gets the same `once`, it does it a single time."""
    headers = {**_HEADERS, "Content-Type": "application/json", "Idempotency-Key": once}
    return _call(Request(address, json.dumps(body).encode(), headers))


def _call(request: Request) -> dict:
    try:
        with urlopen(request, timeout=_TIMEOUT) as response:
            return json.load(response)
    except (HTTPException, OSError, ValueError) as reason:
        problem = f"{reason} on {request.get_method()} {request.full_url.partition('?')[0]}"
        if isinstance(reason, HTTPError):
            with reason:
                if reason.code < 500:
                    raise Rejected(problem, _why(reason)) from reason
        raise Unavailable(problem) from reason


def _why(answer: HTTPError) -> str:
    """The code of the error. Not the words around it: they may have an address in them, and end up in the log."""
    try:
        code = json.load(answer)["error"]["code"]
    except (HTTPException, KeyError, OSError, TypeError, ValueError):
        code = None
    return code if isinstance(code, str) and code.isidentifier() else str(answer.code)
