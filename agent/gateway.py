"""The gateway of Fly.io. It calls other services for the agent and adds their keys, which the Sprite never sees."""

import json
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.request import Request, urlopen

GATEWAY = "http://sprite.internal/v1/gateway"
_TIMEOUT = 40  # seconds


class Unavailable(Exception):
    """The service does not answer, or this Sprite has no connector for it."""


def connector(host: str) -> str:
    """The address of a service behind the gateway. After it come the same paths as in the service's own API."""
    for connection in get(f"{GATEWAY}/list")["connections"]:
        if connection["upstream_host"] == host:
            return connection["gateway_base_url"]
    raise Unavailable(f"this Sprite has no connector for {host}")


def get(address: str) -> dict:
    request = Request(address, headers={"User-Agent": "Mask4AI-Agent", "Accept": "application/json"})
    try:
        with urlopen(request, timeout=_TIMEOUT) as response:
            return json.load(response)
    except (HTTPException, OSError, ValueError) as reason:
        if isinstance(reason, HTTPError):
            reason.close()
        raise Unavailable(f"{reason} on GET {address.partition('?')[0]}") from reason
