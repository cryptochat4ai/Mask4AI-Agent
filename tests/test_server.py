import json
import os
import tempfile
import unittest
from pathlib import Path

from agent import private_file
from agent.cc4.account import Account, SessionOnly
from agent.cc4.passkey import WrongSite
from agent.cc4.server import Refused, Server, Unreachable

from .fake_server import OWNER, FakeServer


class Login(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.fake = FakeServer(Path(folder.name))
        self.addCleanup(self.fake.close)
        self.server = self.enterContext(Server(Account(self.fake.account_file)))

    def saved(self) -> dict:
        return json.loads(self.fake.account_file.read_text(encoding="utf-8"))

    def test_logs_in_with_the_passkey_when_needed(self):
        self.assertEqual(len(self.server.get("/api/contacts")), 3)
        self.assertEqual(self.saved()["session"], self.fake.session)
        self.assertEqual(self.saved()["passkey"]["counter"], 1)

    def test_the_session_is_used_again(self):
        self.server.get("/api/contacts")
        with Server(Account(self.fake.account_file)) as another_run:
            another_run.get("/api/contacts")
        self.assertEqual(len(self.fake.replaced), 1, "one login is enough")

    def test_a_new_login_replaces_the_expired_session(self):
        self.server.get("/api/contacts")
        old, self.fake.session = self.fake.session, "expired"
        self.server.get("/api/contacts")
        self.assertEqual(self.fake.replaced, [None, old], "the old session goes along: always one device")
        self.assertEqual(self.saved()["passkey"]["counter"], 2)

    def test_the_passkey_does_not_answer_other_sites(self):
        account = Account(self.fake.account_file)
        with self.assertRaises(WrongSite):
            account.sign_login({"challenge": "abc", "rpId": "example.com"})

    def test_only_https_outside_this_machine(self):
        self.fake.account_file.write_text(json.dumps({**self.saved(), "site": "http://example.com"}), encoding="utf-8")
        with self.assertRaises(ValueError):
            Server(Account(self.fake.account_file))

    def test_redirects_are_not_followed(self):
        self.server.get("/api/contacts")
        self.fake.answer_next = (302, {})
        with self.assertRaises(Refused):
            self.server.get("/api/contacts")

    def test_a_refusal_does_not_repeat_codes(self):
        self.fake.answer_next = (409, {"detail": {"error": "too_many_devices", "ticket": "secret-code"}})
        with self.assertRaises(Refused) as caught:
            self.server.get("/api/contacts")
        self.assertEqual(str(caught.exception), "409 too_many_devices")

    @unittest.skipUnless(os.name == "posix", "Windows protects the user's folder instead")
    def test_an_account_file_open_to_others_is_not_used(self):
        self.fake.account_file.chmod(0o644)
        with self.assertRaises(private_file.NotPrivate):
            Account(self.fake.account_file)


class OnlyTheSession(unittest.TestCase):
    setUp = Login.setUp

    def test_another_program_follows_the_agent_and_never_logs_in(self):
        self.server.get("/api/contacts")
        with Server(SessionOnly(self.fake.account_file)) as another:
            self.assertEqual(len(another.get("/api/contacts")), 3)
            self.fake.session = "expired"
            with self.assertRaisesRegex(Refused, "401"):
                another.get("/api/contacts")
            self.assertEqual(len(self.fake.replaced), 1)
            self.server.get("/api/contacts")  # the agent logs in again
            self.assertEqual(len(another.get("/api/contacts")), 3)


class Connection(unittest.TestCase):
    setUp = Login.setUp

    def test_a_get_is_asked_again_after_a_cut(self):
        self.server.get("/api/contacts")
        self.fake.drop_next = 1
        self.assertEqual(len(self.server.get("/api/contacts")), 3)

    def test_a_post_goes_out_only_once(self):
        self.server.get("/api/contacts")
        self.fake.requests.clear()
        self.fake.drop_next = 1
        with self.assertRaises(Unreachable):
            self.server.post("/api/messages", {"to": OWNER})
        self.assertEqual(self.fake.requests, ["POST /api/messages"])

    def test_a_busy_server_is_worth_another_try(self):
        for status in (429, 500, 503):
            self.fake.answer_next = (status, {"detail": "later"})
            with self.subTest(status=status), self.assertRaises(Unreachable):
                self.server.get("/api/contacts")

    def test_no_server_at_all(self):
        self.fake.close()
        with self.assertRaises(Unreachable):
            self.server.get("/api/contacts")


if __name__ == "__main__":
    unittest.main()
