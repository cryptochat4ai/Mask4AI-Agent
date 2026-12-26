"""A small stand-in for the CryptoChat4AI server: the few calls the agent makes, real encryption, made-up people."""

import hashlib
import json
import os
import secrets
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat

from agent.cc4 import base64url
from agent.cc4.sealing import PrivateKey

from .local_site import LocalSite

AGENT, OWNER, STRANGER = 100, 200, 300
NAMES = {AGENT: "robot", OWNER: "olivia", STRANGER: "sam"}
RP_ID = "localhost"


def new_key(version: int = 1) -> PrivateKey:
    return PrivateKey(version, os.urandom(32), os.urandom(32))


class FakeServer(LocalSite):
    """One agent with its account file in `folder`, its owner, and a stranger who is a contact too."""

    def __init__(self, folder: Path):
        super().__init__()
        self.keys = {OWNER: new_key(), STRANGER: new_key()}
        self.chats: dict[int, list[dict]] = {OWNER: [], STRANGER: []}  # as the agent downloads them
        self.session: str | None = None  # the one that is valid now
        self.replaced: list[str | None] = []  # the session that came with each login
        # What the masking engine answers: always the same, or something that depends on the text
        self.engine_says: object | Callable[[str], object] = {"lang": "en", "other_language": False, "found": []}
        self.engine_read: list[str] = []
        self.subscription: dict | None = None  # where the agent wants its notifications
        self._challenge = ""
        self._logins = 0
        self.account_file = folder / "account.json"
        self._create_account()

    def _create_account(self) -> None:
        x25519, seed = os.urandom(32), os.urandom(32)
        self.keys[AGENT] = PrivateKey(1, x25519, seed)
        self._passkey = ec.generate_private_key(ec.SECP256R1())
        pem = self._passkey.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption())
        account = {
            "site": self.site,
            "rp_id": RP_ID,
            "id": AGENT,
            "username": NAMES[AGENT],
            "owner_id": OWNER,
            "session": None,
            "passkey": {
                "private_key_pem": pem.decode(),
                "credential_id": base64url.encode(b"robot's passkey"),
                "user_handle": base64url.encode(b"robot"),
                "counter": 0,
            },
            "ring": {"keys": [{"v": 1, "x": base64url.encode(x25519), "w": base64url.encode(seed)}]},
        }
        self.account_file.write_text(json.dumps(account), encoding="utf-8")
        self.account_file.chmod(0o600)

    # ---------- what people do ----------

    def write(self, text: str, writer: int = OWNER, written: datetime | None = None, **envelope) -> dict:
        """A message for the agent, sealed by its writer like the app does. Returns the row, as the server has it."""
        content = {
            "v": 1,
            "from": NAMES[writer],
            "to": NAMES[AGENT],
            "ts": (written or datetime.now(UTC)).isoformat(),
            "text": text,
            **envelope,
        }
        nonce, sealed = self.keys[writer].seal(json.dumps(content).encode(), self.keys[AGENT].public)
        return self.add_row(writer, nonce=base64url.encode(nonce), ciphertext=base64url.encode(sealed))

    def add_row(self, chat: int, **fields) -> dict:
        row = {
            "id": 1 + max((row["id"] for rows in self.chats.values() for row in rows), default=0),
            "outgoing": 0,
            "nonce": "",
            "ciphertext": "",
            "scheme": 2,
            "kv": 1,
            "peer_kv": self.keys[chat].public.version,
            "event": None,
            "deleted_at": None,
            **fields,
        }
        self.chats[chat].append(row)
        return row

    def replies(self) -> list[dict]:
        """What the owner reads in the app after the agent has written."""
        return [self._envelope(row["for_owner"], OWNER) for row in self.chats[OWNER] if row["outgoing"]]

    def own_copies(self) -> list[dict]:
        return [self._envelope(row, AGENT) for row in self.chats[OWNER] if row["outgoing"]]

    def _envelope(self, row: dict, reader: int) -> dict:
        nonce, sealed = base64url.decode(row["nonce"]), base64url.decode(row["ciphertext"])
        return json.loads(self.keys[reader].open(nonce, sealed, writer=self.keys[AGENT].public))

    # ---------- what the server answers ----------

    def answer(self, method, path, query, body, headers):
        cookie = headers.get("Cookie", "").removeprefix("cc4s=") or None
        if path == "/api/login/begin":
            self._challenge = secrets.token_urlsafe(16)
            options = {"challenge": self._challenge, "rpId": RP_ID, "allowCredentials": []}
            return 200, {"flow_id": "flow", "options": json.dumps(options)}, {}
        if path == "/api/login/finish":
            self._check_login(body["credential"])
            self.replaced.append(cookie)
            self.session = secrets.token_urlsafe(16)
            session = f"cc4s={self.session}; HttpOnly; Max-Age=604800; Path=/; SameSite=lax"
            return 200, {"ok": True}, {"Set-Cookie": session}
        if self.session is None or cookie != self.session:
            return 401, {"detail": "Session expired"}, {}
        return 200, self._logged_in(method, path, query, body), {}

    def _logged_in(self, method: str, path: str, query: dict, body: dict) -> object:
        if path == "/api/contacts":
            return [{"id": number, "username": name} for number, name in NAMES.items()]
        if path.startswith("/api/keys/"):
            key = self.keys[int(path.rpartition("/")[2])].public
            entry = {"public_key": base64url.encode(key.x25519), "xwing_key": base64url.encode(key.hybrid)}
            return {"version": key.version, "keys": {str(key.version): entry}}
        if path == "/api/messages" and method == "GET":
            return [row for row in self.chats[int(query["peer"])] if row["id"] > int(query["after"])]
        if path == "/api/messages":
            for_owner = {"nonce": body["nonce"], "ciphertext": body["ciphertext"]}
            own = {"nonce": body["self_nonce"], "ciphertext": body["self_ciphertext"]}
            return {"ok": True, "id": self.add_row(body["to"], outgoing=1, for_owner=for_owner, **own)["id"]}
        if path == "/api/push/subscribe":
            self.subscription = body
            return {"ok": True}
        if path == "/api/masking/mask":
            self.engine_read.append(body["text"])
            return self.engine_says(body["text"]) if callable(self.engine_says) else self.engine_says
        raise AssertionError(f"the agent should never call {method} {path}")

    def _check_login(self, credential: dict) -> None:
        """The checks a real server makes on a passkey."""
        response = {name: base64url.decode(value) for name, value in credential["response"].items()}
        client, authenticator = response["clientDataJSON"], response["authenticatorData"]
        self._passkey.public_key().verify(
            response["signature"], authenticator + hashlib.sha256(client).digest(), ec.ECDSA(SHA256())
        )
        said = json.loads(client)
        assert (said["type"], said["challenge"], said["origin"]) == ("webauthn.get", self._challenge, self.site)
        assert authenticator[:32] == hashlib.sha256(RP_ID.encode()).digest()
        assert authenticator[32] == 0x05, "user present and verified"
        counter = int.from_bytes(authenticator[33:], "big")
        assert counter > self._logins, "the counter must grow at every login"
        self._logins = counter
