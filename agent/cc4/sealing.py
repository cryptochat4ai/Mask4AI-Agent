"""Hybrid Post-Quantum encryption of CryptoChat4AI messages.

The key of each message mixes two shared secrets:

* a hybrid one, ML-KEM-1024 + P-384, made new for every message towards the reader's public key. Whoever records the
  message has to break both to compute it: the post-quantum algorithm and the classical curve;
* an X25519 one between the long-term keys of writer and reader. Only those two can compute it, so a message that
  opens was really written by the account it says.

XSalsa20-Poly1305 then closes the text and reveals any change made on the way.

The algorithms come from `cryptography` and PyNaCl. The way they are combined is the one of the CryptoChat4AI app
("scheme 2"): the app opens what the agent writes, and the other way around.
"""

import hashlib
import os
from dataclasses import dataclass

from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.mlkem import MLKEM1024PrivateKey, MLKEM1024PublicKey
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from nacl.exceptions import CryptoError
from nacl.secret import SecretBox

SCHEME = 2
KEM_BYTES = 1568  # ML-KEM-1024: a public key, and also a capsule
POINT_BYTES = 97  # P-384: an uncompressed point
HYBRID_BYTES = KEM_BYTES + POINT_BYTES

_CURVE = ec.SECP384R1()
_HYBRID_LABEL = b"cc4-p384-mlkem1024"
_MESSAGE_LABEL = b"cc4-msg-v3"


class CannotOpen(Exception):
    """The message is damaged, is for another key, or was not written by the expected account."""


@dataclass(frozen=True)
class PublicKey:
    """The public half of an account's key: enough to write to the account and to recognize what it writes."""

    version: int
    x25519: bytes
    hybrid: bytes  # ML-KEM-1024 public key, then P-384 point

    def __post_init__(self):
        if len(self.x25519) != 32 or len(self.hybrid) != HYBRID_BYTES:
            raise ValueError("not a CryptoChat4AI public key")


class PrivateKey:
    """One version of an account's own key, rebuilt from the two 32-byte secrets in its key ring."""

    def __init__(self, version: int, x25519: bytes, seed: bytes):
        if len(seed) != 32:
            raise ValueError("the seed must be 32 bytes long")
        # The seed grows into 64 bytes for ML-KEM-1024 and 64 for a P-384 scalar between 1 and n - 1
        material = hashlib.shake_256(seed).digest(128)
        scalar = 1 + int.from_bytes(material[64:], "big") % (_CURVE.group_order - 1)
        self._kem = MLKEM1024PrivateKey.from_seed_bytes(material[:64])
        self._curve = ec.derive_private_key(scalar, _CURVE)
        self._x25519 = X25519PrivateKey.from_private_bytes(x25519)
        self.public = PublicKey(
            version,
            x25519=self._x25519.public_key().public_bytes_raw(),
            hybrid=self._kem.public_key().public_bytes_raw() + _to_bytes(self._curve.public_key()),
        )

    def seal(self, text: bytes, reader: PublicKey) -> tuple[bytes, bytes]:
        """Close `text` so that only `reader` can open it. Returns the nonce and the sealed message."""
        reader_kem, reader_point = _split(reader.hybrid)
        kem_secret, capsule = MLKEM1024PublicKey.from_public_bytes(reader_kem).encapsulate()
        single_use = ec.generate_private_key(_CURVE)
        point = _to_bytes(single_use.public_key())
        curve_secret = single_use.exchange(ec.ECDH(), _to_point(reader_point))

        hybrid_secret = _hybrid_secret(kem_secret, curve_secret, point, reader_point)
        box = SecretBox(_message_key(hybrid_secret, self._shared_with(reader), writer=self.public, reader=reader))
        nonce = os.urandom(SecretBox.NONCE_SIZE)
        return nonce, capsule + point + box.encrypt(text, nonce).ciphertext

    def open(self, nonce: bytes, sealed: bytes, writer: PublicKey) -> bytes:
        """The text of a message for this key, if `writer` wrote it; otherwise raises CannotOpen."""
        capsule, point = _split(sealed[:HYBRID_BYTES])
        try:
            kem_secret = self._kem.decapsulate(capsule)
            curve_secret = self._curve.exchange(ec.ECDH(), _to_point(point))
            _, own_point = _split(self.public.hybrid)
            hybrid_secret = _hybrid_secret(kem_secret, curve_secret, point, own_point)
            box = SecretBox(_message_key(hybrid_secret, self._shared_with(writer), writer=writer, reader=self.public))
            return box.decrypt(sealed[HYBRID_BYTES:], nonce)
        except (ValueError, CryptoError) as reason:
            raise CannotOpen("it was changed, is for another key, or somebody else wrote it") from reason

    def _shared_with(self, other: PublicKey) -> bytes:
        return self._x25519.exchange(X25519PublicKey.from_public_bytes(other.x25519))


def _hybrid_secret(kem_secret: bytes, curve_secret: bytes, single_use_point: bytes, reader_point: bytes) -> bytes:
    return hashlib.sha3_256(kem_secret + curve_secret + single_use_point + reader_point + _HYBRID_LABEL).digest()


def _message_key(hybrid_secret: bytes, identity_secret: bytes, *, writer: PublicKey, reader: PublicKey) -> bytes:
    """Writer and reader are part of the key, in this order: a message cannot be turned around or moved elsewhere."""
    mixed = _MESSAGE_LABEL + hybrid_secret + identity_secret + writer.x25519 + reader.x25519
    return hashlib.blake2b(mixed, digest_size=SecretBox.KEY_SIZE).digest()


def _split(hybrid: bytes) -> tuple[bytes, bytes]:
    """A hybrid public key, or the start of a sealed message, has an ML-KEM part and then a P-384 point."""
    return hybrid[:KEM_BYTES], hybrid[KEM_BYTES:]


def _to_bytes(point: ec.EllipticCurvePublicKey) -> bytes:
    return point.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)


def _to_point(data: bytes) -> ec.EllipticCurvePublicKey:
    return ec.EllipticCurvePublicKey.from_encoded_point(_CURVE, data)
