"""A passkey held by the agent: it signs the login the way a phone or a PC does for a person."""

import hashlib
import json

from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.serialization import load_pem_private_key

from . import base64url

_USER_PRESENT_AND_VERIFIED = 0x01 | 0x04


class WrongSite(Exception):
    """The login challenge is for another site: a passkey never answers those."""


def sign_login(passkey: dict, challenge: dict, *, site: str, rp_id: str) -> dict:
    """The answer to a login challenge, in the format browsers use (WebAuthn, ES256).

    `passkey` has `private_key_pem`, `credential_id`, `user_handle` and `counter`. The counter must be higher than the
    one of the last login: it is how a server notices a copied passkey.
    """
    if challenge.get("rpId") != rp_id:
        raise WrongSite(f"login challenge for {challenge.get('rpId')!r} instead of {rp_id!r}")

    client_data = json.dumps(
        {"type": "webauthn.get", "challenge": challenge["challenge"], "origin": site, "crossOrigin": False}
    ).encode()
    authenticator_data = (
        hashlib.sha256(rp_id.encode()).digest()
        + bytes([_USER_PRESENT_AND_VERIFIED])
        + passkey["counter"].to_bytes(4, "big")
    )
    key = load_pem_private_key(passkey["private_key_pem"].encode(), password=None)
    signature = key.sign(authenticator_data + hashlib.sha256(client_data).digest(), ec.ECDSA(SHA256()))
    return {
        "type": "public-key",
        "id": passkey["credential_id"],
        "rawId": passkey["credential_id"],
        "response": {
            "clientDataJSON": base64url.encode(client_data),
            "authenticatorData": base64url.encode(authenticator_data),
            "signature": base64url.encode(signature),
            "userHandle": passkey["user_handle"],
        },
        "clientExtensionResults": {},
    }
