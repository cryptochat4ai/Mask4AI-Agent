"""Notifications of new messages, the same that a phone gets."""

import os

from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from . import base64url
from .server import Server


def subscribe(server: Server, address: str) -> None:
    """From now on, when somebody writes to the agent, CryptoChat4AI sends a notification to `address`.

    It is sealed for the key given here (Web Push, RFC 8291). The agent does not need to read it, so nobody keeps the
    other half of the key: whoever sees a notification pass learns nothing from it. Asking twice does no harm.
    """
    key = ec.generate_private_key(ec.SECP256R1()).public_key()
    point = key.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    keys = {"p256dh": base64url.encode(point), "auth": base64url.encode(os.urandom(16))}
    server.post("/api/push/subscribe", {"endpoint": address, **keys})
