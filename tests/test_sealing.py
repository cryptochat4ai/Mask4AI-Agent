import json
import unittest
from pathlib import Path

from agent.cc4 import base64url
from agent.cc4.sealing import HYBRID_BYTES, KEM_BYTES, CannotOpen, PrivateKey, PublicKey

from .fake_server import new_key

TEXT = "Ping 🙈".encode()


class Sealing(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.olivia, cls.robot, cls.sam = new_key(), new_key(), new_key()

    def test_opens_a_message_sealed_by_cryptochat4ai(self):
        sample = json.loads((Path(__file__).parent / "data/sealed_by_cryptochat4ai.json").read_text(encoding="utf-8"))
        decode = base64url.decode
        reader = PrivateKey(1, decode(sample["reader"]["x"]), decode(sample["reader"]["w"]))
        writer = PublicKey(1, decode(sample["writer"]["x25519"]), decode(sample["writer"]["hybrid"]))
        text = reader.open(decode(sample["nonce"]), decode(sample["sealed"]), writer)
        self.assertEqual(text.decode(), sample["text"])

    def test_the_reader_opens_it(self):
        nonce, sealed = self.olivia.seal(TEXT, self.robot.public)
        self.assertEqual(self.robot.open(nonce, sealed, writer=self.olivia.public), TEXT)

    def test_the_same_text_never_looks_the_same(self):
        self.assertNotEqual(self.olivia.seal(TEXT, self.robot.public), self.olivia.seal(TEXT, self.robot.public))

    def test_nobody_else_opens_it(self):
        nonce, sealed = self.olivia.seal(TEXT, self.robot.public)
        for other in (self.sam, self.olivia):
            with self.assertRaises(CannotOpen):
                other.open(nonce, sealed, writer=self.olivia.public)

    def test_nobody_can_pretend_to_be_the_writer(self):
        nonce, sealed = self.sam.seal(TEXT, self.robot.public)
        with self.assertRaises(CannotOpen):
            self.robot.open(nonce, sealed, writer=self.olivia.public)

    def test_every_change_is_noticed(self):
        nonce, sealed = self.olivia.seal(TEXT, self.robot.public)
        for place in (0, KEM_BYTES, KEM_BYTES + 40, HYBRID_BYTES, len(sealed) - 1):
            changed = bytearray(sealed)
            changed[place] ^= 1
            with self.subTest(place=place), self.assertRaises(CannotOpen):
                self.robot.open(nonce, bytes(changed), writer=self.olivia.public)
        with self.assertRaises(CannotOpen):
            self.robot.open(bytes(24), sealed, writer=self.olivia.public)

    def test_pieces_of_a_message_do_not_open(self):
        nonce, sealed = self.olivia.seal(TEXT, self.robot.public)
        for length in (0, 100, KEM_BYTES, HYBRID_BYTES, HYBRID_BYTES + 5, len(sealed) - 1):
            with self.subTest(length=length), self.assertRaises(CannotOpen):
                self.robot.open(nonce, sealed[:length], writer=self.olivia.public)
        with self.assertRaises(CannotOpen):
            self.robot.open(nonce[:10], sealed, writer=self.olivia.public)


if __name__ == "__main__":
    unittest.main()
