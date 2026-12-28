"""The agent's only conversation: the one with its owner."""

import json
import logging
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime

from . import base64url
from .account import Account
from .memory import Memory
from .sealing import SCHEME, CannotOpen, PublicKey
from .server import Server, Unreachable

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Message:
    id: int
    text: str
    forwarded: bool  # somebody else's words, passed on by the owner
    written: float = field(default_factory=time.time)  # when, by the clock of the owner


class NoOwner(Exception):
    """The account has no owner yet, or the owner is no longer among its contacts."""


class OwnerChat:
    """Only the owner's chat is ever downloaded. Other accounts may write to the agent, but it never reads them."""

    def __init__(self, server: Server, account: Account, memory: Memory):
        self._server = server
        self._account = account
        self._memory = memory
        if memory.owner is None:
            self._meet_owner()
        self._owner_name: str = memory.owner["username"]
        self._owner_key = PublicKey(
            memory.owner["version"],
            x25519=base64url.decode(memory.owner["x25519"]),
            hybrid=base64url.decode(memory.owner["hybrid"]),
        )

    def _meet_owner(self) -> None:
        """Note the owner's name and public key, the first time only. From then on the agent trusts that key and no
        other: even if the server offered a new one, nobody could use it to give orders."""
        contacts = {contact["id"]: contact for contact in self._server.get("/api/contacts")}
        owner = contacts.get(self._account.owner_id)
        if owner is None:
            raise NoOwner("the owner is not among the agent's contacts")
        keys = self._server.get(f"/api/keys/{owner['id']}")
        key = keys["keys"][str(keys["version"])]
        self._memory.owner = {
            "username": owner["username"],
            "version": keys["version"],
            "x25519": key["public_key"],
            "hybrid": key["xwing_key"],
        }
        self._memory.save()
        log.info("met the owner")

    def new_messages(self) -> Iterator[Message]:
        """What the owner wrote since the last time, oldest first.

        A message is noted as read before the agent works on it: if something breaks halfway, an order is lost, but it
        is never carried out twice.
        """
        while rows := self._server.get("/api/messages", peer=self._account.owner_id, after=self._memory.last_id):
            for row in rows:
                message = self._read(row)
                self._memory.last_id = row["id"]
                self._memory.save()
                if message:
                    yield message

    def _read(self, row: dict) -> Message | None:
        if row["outgoing"] or row["event"] or row["deleted_at"]:  # the agent's own, a notice of the app, or deleted
            return None
        try:
            return self._open(row)
        except (CannotOpen, KeyError, TypeError, ValueError) as reason:  # never let one bad message stop the agent
            log.warning("message %s ignored: %s", row["id"], reason)
            return None

    def _open(self, row: dict) -> Message:
        if row["scheme"] != SCHEME:
            raise CannotOpen("it uses another kind of encryption")
        if row["peer_kv"] != self._owner_key.version:
            raise CannotOpen("the owner's key has changed since the agent met them")
        if row["kv"] not in self._account.keys:
            raise CannotOpen("it is for a key that the agent does not have")
        nonce, sealed = base64url.decode(row["nonce"]), base64url.decode(row["ciphertext"])
        envelope = json.loads(self._account.keys[row["kv"]].open(nonce, sealed, writer=self._owner_key))
        if (envelope["from"], envelope["to"]) != (self._owner_name, self._account.username):
            raise CannotOpen("the names inside are not those of this chat")
        written = datetime.fromisoformat(envelope["ts"]).timestamp()
        if not self._memory.first_time(nonce + sealed, written):
            raise CannotOpen("it is a copy, or more than a day old")
        return Message(row["id"], str(envelope.get("text") or ""), forwarded="fwd" in envelope, written=written)

    def reply(self, text: str) -> None:
        """Write to the owner, as a 🙈 Private message: one that no AI may read, not even the owner's in the app."""
        now = datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        envelope = {"v": 1, "from": self._account.username, "to": self._owner_name, "ts": now, "text": text}
        plain = json.dumps({**envelope, "level": "private"}, ensure_ascii=False).encode()
        key = self._account.key
        nonce, sealed = key.seal(plain, reader=self._owner_key)
        own_nonce, own_sealed = key.seal(plain, reader=key.public)  # the copy that stays in the agent's own chat
        message = {
            "to": self._account.owner_id,
            "scheme": SCHEME,
            "nonce": base64url.encode(nonce),
            "ciphertext": base64url.encode(sealed),
            "peer_kv": self._owner_key.version,
            "self_nonce": base64url.encode(own_nonce),
            "self_ciphertext": base64url.encode(own_sealed),
            "my_kv": key.public.version,
        }
        # Better the same answer twice than no answer: unlike an order, a reply can be sent again
        for wait in (2, 10):
            try:
                self._server.post("/api/messages", message)
                return
            except Unreachable as reason:
                log.warning("reply not sent, trying again: %s", reason)
                time.sleep(wait)
        self._server.post("/api/messages", message)
