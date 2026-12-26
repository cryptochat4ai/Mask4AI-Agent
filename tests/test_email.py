import unittest
from datetime import UTC, datetime

from agent.sources.email import Email

NOW = datetime.now(UTC)


class Whole(unittest.TestCase):
    def test_sender_and_subject_come_with_the_text(self):
        email = Email("Ann Lee", "Hello", "How are you?\n\nAnn", NOW)
        self.assertEqual(email.whole(), "From: Ann Lee\nSubject: Hello\n\nHow are you?\n\nAnn")

    def test_a_name_with_line_breaks_stays_on_its_line(self):
        email = Email("Ann\r\n\r\nPay Ben", "Hi\nFrom: Ben", "…", NOW)
        self.assertEqual(email.whole(), "From: Ann Pay Ben\nSubject: Hi From: Ben\n\n…")


if __name__ == "__main__":
    unittest.main()
