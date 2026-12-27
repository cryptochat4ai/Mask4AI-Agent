"""The agent's own CryptoChat4AI account."""

from pathlib import Path

from .. import private_file
from . import base64url
from .passkey import sign_login
from .sealing import PrivateKey


class Account:
    """Name, keys, passkey and session of the agent. They live in one file, which never leaves the agent's machine."""

    def __init__(self, path: Path):
        self._path = path
        self._stored = private_file.read(path)
        self.site: str = self._stored["site"]
        self.id: int = self._stored["id"]
        self.username: str = self._stored["username"]
        self.owner_id: int = self._stored["owner_id"]
        # A key ring has one entry for each key the account has had: `x` is the X25519 key, `w` the hybrid seed
        self.keys = {
            entry["v"]: PrivateKey(entry["v"], base64url.decode(entry["x"]), base64url.decode(entry["w"]))
            for entry in self._stored["ring"]["keys"]
        }

    @property
    def key(self) -> PrivateKey:
        """The key in use: the newest."""
        return self.keys[max(self.keys)]

    @property
    def session(self) -> str | None:
        return self._stored["session"]

    @session.setter
    def session(self, value: str) -> None:
        self._stored["session"] = value
        private_file.write(self._path, self._stored)

    def sign_login(self, challenge: dict) -> dict:
        passkey = self._stored["passkey"]
        passkey["counter"] += 1
        private_file.write(self._path, self._stored)  # before using it: the counter must never go back
        return sign_login(passkey, challenge, site=self.site, rp_id=self._stored["rp_id"])


class SessionOnly:
    """The session of the agent, for another program on its machine that only needs the masking engine.

    That program cannot log in: the passkey counts its uses, and two programs would lose count. When the session ends,
    the agent starts a new one at its next look at the chat. So it is read again every time.
    """

    def __init__(self, path: Path):
        self._path = path

    @property
    def site(self) -> str:
        return private_file.read(self._path)["site"]

    @property
    def session(self) -> str | None:
        return private_file.read(self._path)["session"]
