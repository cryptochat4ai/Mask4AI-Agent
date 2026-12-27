import contextlib
import io
import smtplib
import ssl
import unittest
from email import message_from_bytes, policy
from unittest.mock import patch

import demo
from demo import send

ACCOUNT, INBOX = "tests@example.com", "agent@example.org"


class Gmail:
    """The part of `smtplib.SMTP` that the script uses. It keeps the emails as they travel, in bytes."""

    def __init__(self, host, port, **options):
        self.address, self.options, self.security, self.sent = (host, port), options, None, []

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def starttls(self, context):
        self.security = context

    def login(self, account, password):
        assert self.security, "the password must not travel in the clear"
        if (account, password) != (ACCOUNT, "abcdefghijklmnop"):
            raise smtplib.SMTPAuthenticationError(535, b"BadCredentials")

    def send_message(self, message):
        self.sent.append(message.as_bytes())


class Send(unittest.TestCase):
    def send(self, *arguments: str, password: str = "abcd efgh ijkl mnop ") -> int:
        self.said, self.gmail = io.StringIO(), None

        def connect(*args, **options):
            self.gmail = Gmail(*args, **options)
            return self.gmail

        with (
            patch("sys.argv", ["send", *arguments]),
            patch.object(send, "getpass", return_value=password),
            patch.object(send.time, "sleep") as self.sleep,
            patch.object(smtplib, "SMTP", connect),
            contextlib.redirect_stdout(self.said),
        ):
            return send.main()

    def test_the_emails_leave_with_the_names_of_who_wrote_them(self):
        self.assertEqual(self.send(ACCOUNT, INBOX), 0)
        self.assertEqual(self.gmail.address, ("smtp.gmail.com", 587))
        self.assertEqual(self.sleep.call_count, len(demo.EMAILS) - 1)
        for raw, email in zip(self.gmail.sent, demo.EMAILS, strict=True):
            raw.decode("ascii")
            message = message_from_bytes(raw, policy=policy.default)
            [sender] = message["From"].addresses
            self.assertEqual((sender.display_name, sender.addr_spec), (email.sender, ACCOUNT))
            self.assertEqual((message["To"], message["Subject"]), (INBOX, email.subject))
            self.assertEqual(message.get_content().strip(), email.text)

    def test_with_numbers_only_those_emails_leave(self):
        self.assertEqual(self.send(ACCOUNT, INBOX, "7", "1"), 0)
        subjects = [message_from_bytes(raw, policy=policy.default)["Subject"] for raw in self.gmail.sent]
        self.assertEqual(subjects, [demo.EMAILS[6].subject, demo.EMAILS[0].subject])
        self.assertIn("2 of 2 sent", self.said.getvalue())

    def test_with_a_number_that_no_email_has_nothing_leaves(self):
        for number in ("0", "8", "-1", "seven"):
            with self.subTest(number):
                self.assertEqual(self.send(ACCOUNT, INBOX, "7", number), 1)
                self.assertIsNone(self.gmail)
                self.assertIn("from 1 to 7", self.said.getvalue())

    def test_the_connection_is_checked_and_does_not_tell_the_name_of_the_computer(self):
        self.send(ACCOUNT, INBOX)
        self.assertTrue(self.gmail.security.check_hostname)
        self.assertIs(self.gmail.security.verify_mode, ssl.CERT_REQUIRED)
        self.assertEqual(self.gmail.options["local_hostname"], "localhost")

    def test_a_wrong_password_sends_nothing(self):
        self.assertEqual(self.send(ACCOUNT, INBOX, password="the real one"), 1)
        self.assertEqual(self.gmail.sent, [])
        self.assertIn("app password", self.said.getvalue())
        self.assertNotIn("the real one", self.said.getvalue())

    def test_without_the_two_addresses_it_says_what_it_wants(self):
        self.assertEqual(self.send(ACCOUNT), 1)
        self.assertIsNone(self.gmail)
        self.assertIn("Usage", self.said.getvalue())


if __name__ == "__main__":
    unittest.main()
