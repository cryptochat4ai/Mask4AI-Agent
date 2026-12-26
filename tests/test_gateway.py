import unittest
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from agent.gateway import Unavailable, connector
from agent.sources.nightmail import Nightmail

from .fake_gateway import PAGE, FakeGateway

LONG_AGO = datetime(2026, 1, 1, tzinfo=UTC)


class WithGateway(unittest.TestCase):
    def setUp(self):
        self.gateway = FakeGateway()
        self.addCleanup(self.gateway.close)
        self.enterContext(patch("agent.gateway.GATEWAY", self.gateway.site))


class Connector(WithGateway):
    def test_a_service_is_found_by_its_address(self):
        self.assertEqual(connector("nightmail.dev"), f"{self.gateway.site}/nightmail.dev")

    def test_without_a_connector_it_says_which_one_is_missing(self):
        self.gateway.hosts = ["api.anthropic.com"]
        self.assertRaisesRegex(Unavailable, "no connector for nightmail.dev", connector, "nightmail.dev")

    def test_a_gateway_that_does_not_work(self):
        self.gateway.answer_next = (502, {})
        self.assertRaisesRegex(Unavailable, "502", connector, "nightmail.dev")
        self.gateway.drop_next = 1
        self.assertRaises(Unavailable, connector, "nightmail.dev")


class Inbox(WithGateway):
    def setUp(self):
        super().setUp()
        self.inbox = Nightmail()

    def since(self, moment: datetime = LONG_AGO) -> list[str]:
        return [email.text for email in self.inbox.since(moment)]

    def test_an_email_as_the_agent_needs_it(self):
        self.gateway.arrive("Ann Lee", "Hello", "\nHow are you?\n", datetime(2026, 12, 26, 18, 30, tzinfo=UTC))
        self.gateway.arrive("", None, None)
        email, empty = self.inbox.since(LONG_AGO)
        self.assertEqual((email.sender, email.subject, email.text), ("Ann Lee", "Hello", "How are you?"))
        self.assertEqual(email.received, datetime(2026, 12, 26, 18, 30, tzinfo=UTC))
        self.assertEqual((empty.sender, empty.subject, empty.text), ("somebody@example.com", "", ""))

    def test_all_the_pages(self):
        texts = [str(number) for number in range(2 * PAGE + 1)]
        for text in texts:
            self.gateway.arrive("Ann", "Hi", text)
        self.assertEqual(self.since(), texts)

    def test_an_email_is_downloaded_once(self):
        self.gateway.arrive("Ann", "Hi", "one")
        self.assertEqual(self.since(), ["one"])
        self.gateway.arrive("Ann", "Hi", "two")
        self.gateway.requests.clear()
        self.assertEqual(self.since(), ["one", "two"])
        asked = [request.rpartition("/")[2] for request in self.gateway.requests]
        self.assertEqual(asked, ["messages?limit=100&after=1", "message-2"])

    def test_old_emails_are_not_downloaded(self):
        now = datetime.now(UTC)
        self.gateway.arrive("Ann", "Hi", "old", now - timedelta(days=5))
        self.gateway.arrive("Ann", "Hi", "new", now)
        self.assertEqual(self.since(now - timedelta(days=1)), ["new"])
        self.assertFalse([request for request in self.gateway.requests if request.endswith("message-1")])
        self.assertEqual(self.since(now + timedelta(days=1)), [])

    def test_after_a_problem_nothing_is_lost_or_doubled(self):
        for text in ("one", "two", "three"):
            self.gateway.arrive("Ann", "Hi", text)
        for broken in ("message-2", "message-3", "inboxes"):
            self.inbox, self.gateway.broken = Nightmail(), broken
            with self.subTest(broken=broken):
                self.assertRaises(Unavailable, self.since)
                self.gateway.broken = None
                self.assertEqual(self.since(), ["one", "two", "three"])


if __name__ == "__main__":
    unittest.main()
