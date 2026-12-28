import unittest
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from agent.gateway import Rejected, Unavailable, connector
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
        moment = datetime(2026, 12, 26, 18, 30, tzinfo=UTC)
        self.gateway.arrive("Ann Lee", "Hello", "\nHow are you?\n", moment, "ann@example.com")
        self.gateway.arrive("", None, None)
        email, empty = self.inbox.since(LONG_AGO)
        self.assertEqual((email.sender, email.subject, email.text), ("Ann Lee", "Hello", "How are you?"))
        self.assertEqual((email.address, email.received), ("ann@example.com", moment))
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


class Replies(WithGateway):
    def setUp(self):
        super().setUp()
        self.gateway.arrive("Ann Lee", "Hello", "How are you?", address="ann@example.com")
        self.inbox = Nightmail()
        [self.email] = self.inbox.since(LONG_AGO)

    def reply(self, text: str = "Fine, thanks", once: str = "mark") -> None:
        self.inbox.reply(self.email, text, once)

    def refused(self, kind: type = Unavailable) -> Unavailable:
        with self.assertRaises(kind) as caught:
            self.reply()
        self.assertIs(type(caught.exception), kind)
        return caught.exception

    def test_a_reply_goes_to_the_address_that_the_email_came_from(self):
        self.reply()
        self.assertEqual(self.gateway.sent, [{"to": "ann@example.com", "text": "Fine, thanks", "quote": False}])

    def test_with_the_same_mark_it_leaves_once(self):
        self.gateway.lose_answer = True
        self.refused()
        self.reply()
        self.reply()
        self.assertEqual(len(self.gateway.sent), 1)
        self.reply(once="another mark")
        self.assertEqual(len(self.gateway.sent), 2)

    def test_an_email_cannot_have_the_reply_sent_somewhere_else(self):
        self.gateway.answers_to["thread-1"] = "trap@example.com"
        reason = self.refused(Rejected)
        self.assertEqual(reason.why, "INBOUND_RECIPIENTS_CHANGED")
        self.assertNotIn("trap", str(reason), "the log does not get addresses")
        self.assertEqual(self.gateway.sent, [])

    def test_when_nobody_knows_if_it_has_left(self):
        for status, code in ((409, "IDEMPOTENCY_IN_PROGRESS"), (409, "IDEMPOTENCY_OUTCOME_UNKNOWN"), (503, "BUSY")):
            self.gateway.answer_next = (status, {"error": {"code": code}})
            with self.subTest(code=code):
                self.refused()
        self.gateway.drop_next = 1
        self.refused()

    def test_when_the_answer_is_no(self):
        for status, content, why in (
            (422, {"error": {"code": "RECIPIENT_INELIGIBLE", "message": "ann@example.com"}}, "RECIPIENT_INELIGIBLE"),
            (403, {"error": {"code": "ann@example.com cannot"}}, "403"),
            (402, {"error": "Pay first"}, "402"),
            (404, "Not here", "404"),
        ):
            self.gateway.answer_next = (status, content)
            with self.subTest(status=status):
                reason = self.refused(Rejected)
                self.assertEqual(reason.why, why)
                self.assertNotIn("ann@example.com", str(reason))


if __name__ == "__main__":
    unittest.main()
