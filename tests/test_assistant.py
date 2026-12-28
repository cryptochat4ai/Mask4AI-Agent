import re
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from agent.assistant import AT_MOST, RECENT, Assistant
from agent.cc4.chat import Message
from agent.cc4.memory import Memory
from agent.cc4.server import Unreachable
from agent.claude import Declined, NoAnswer
from agent.gateway import Unavailable
from agent.mask.labels import Masked
from agent.sources.email import Email

NOW = datetime.now().astimezone()
PERSONAL = {"Ann Lee": "NOME", "Ben Fox": "NOME", "+44 20 7946 0958": "TELEFONO", "Tuesday": "DATO"}


class Engine:
    """The CryptoChat4AI server, as far as masking goes. It finds the words above, and does not know French."""

    def __init__(self):
        self.read: list[str] = []
        self.works = True

    def post(self, path: str, body: dict) -> dict:
        if not self.works:
            raise Unreachable("no answer")
        text = body["text"]
        self.read.append(text)
        places = sorted(
            (*match.span(), kind) for word, kind in PERSONAL.items() for match in re.finditer(re.escape(word), text)
        )
        found = [
            {"start": start, "end": end, "kind": kind, "norm": text[start:end].lower()} for start, end, kind in places
        ]
        return {"other_language": "Bonjour" in text, "found": found}


class Inbox:
    def __init__(self):
        self.emails: list[Email] = []
        self.problem: Exception | None = None
        self.sent: list[tuple[str, str, str]] = []  # the replies: address, text, mark

    def since(self, moment: datetime) -> list[Email]:
        if self.problem:
            raise self.problem
        return [email for email in self.emails if email.received >= moment]

    def reply(self, email: Email, text: str, once: str) -> None:
        self.sent.append((email.address, text, once))
        if self.problem:
            raise self.problem


class Claude:
    """It says what the test wants, and remembers what it was asked."""

    def __init__(self):
        self.says: str | Exception = "OK"
        self.titles: list[list[str]] = []  # of the emails that came with each request
        self.texts: list[list[Masked]] = []  # the same emails
        self.requests: list[Masked] = []
        self.languages: list[str] = []
        self.knows_of = 0  # drafts that have been sent

    def ask(self, letters, request, language, now):
        self.titles.append([letter.title for letter in letters])
        self.texts.append([letter.text for letter in letters])
        self.requests.append(request)
        self.languages.append(language)
        if isinstance(self.says, Exception):
            raise self.says
        return self.says

    def sent(self, language: str) -> None:
        self.knows_of += 1


class Case(unittest.TestCase):
    review = False

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / "memory.json"
        self.memory = Memory(self.file)
        self.memory.review = self.review
        self.engine, self.inbox, self.claude = Engine(), Inbox(), Claude()
        self.assistant = Assistant(self.engine, self.memory, self.inbox, self.claude, self.write_at_once)
        self.at_once: list[tuple[str, int]] = []  # what it wrote before the answer, and after reading how many texts
        self.chat_works = True

    def write_at_once(self, text: str) -> None:
        if not self.chat_works:
            raise Unreachable("no answer")
        self.at_once.append((text, len(self.engine.read)))

    def tearDown(self):
        """In every test: nothing that the engine finds goes to Claude."""
        for text in [*self.claude.requests, *(text for texts in self.claude.texts for text in texts)]:
            self.assertIsInstance(text, Masked)
            for word in PERSONAL:
                self.assertNotIn(word, text)

    def email(
        self,
        text: str,
        sender: str = "Ann Lee",
        subject: str = "Hello",
        ago: timedelta = timedelta(),
        address: str = "ann@example.com",
    ) -> None:
        self.inbox.emails.append(Email(sender, subject, text, NOW - ago, address))

    def write(self, text: str, forwarded: bool = False, **when: float) -> str:
        return self.assistant.answer(Message(1, text, forwarded, **when))


class WithoutReview(Case):
    def test_claude_sees_labels_and_the_owner_reads_the_real_values(self):
        self.email("Call me: +44 20 7946 0958")
        self.claude.says = "[NAME_1] wants a call at [PHONE_1]."
        answer = self.write("What does Ann Lee want?")
        self.assertEqual(self.claude.texts, [["From: [NAME_1]\nSubject: Hello\n\nCall me: [PHONE_1]"]])
        self.assertEqual(self.claude.requests, ["What does [NAME_1] want?"])
        self.assertTrue(answer.startswith("Ann Lee wants a call at +44 20 7946 0958.\n\n🎭 Masked: "), answer)
        self.assertIn("hidden from Claude: 2.", answer)
        self.assertIn("Something can slip through", answer)

    def test_later_only_new_emails_go(self):
        self.email("One")
        self.email("Two", sender="Ben Fox")
        self.write("Summarize")
        self.write("And the first one?")
        self.email("Three")
        self.write("Any news?")
        went = [[text.rpartition("\n")[2] for text in texts] for texts in self.claude.texts]
        self.assertEqual(went, [["One", "Two"], [], ["Three"]])
        self.assertIn("From: [NAME_1]", self.claude.texts[2][0])

    def test_new_emails_take_a_while_so_it_asks_to_wait(self):
        self.write("Summarize")
        self.assertEqual(self.at_once, [])
        self.email("One")
        self.write("Summarize")
        only_the_requests = 2
        self.assertEqual(self.at_once, [("*crypto54* One moment: I am reading your emails.", only_the_requests)])
        self.write("Thanks")
        self.assertEqual(len(self.at_once), 1)
        self.email("Two")
        self.write("Riassumi le email")
        self.assertEqual([text for text, _ in self.at_once[1:]], ["*crypto54* Un momento: leggo le tue email."])

    def test_the_answer_comes_even_if_it_could_not_ask_to_wait(self):
        self.email("One")
        self.chat_works = False
        with self.assertLogs("agent.assistant", "WARNING"):
            self.assertTrue(self.write("Summarize").startswith("OK"))

    def test_the_engine_reads_each_email_once(self):
        self.email("One")
        self.email("Bonjour")
        self.claude.says = NoAnswer("busy")
        with self.assertLogs("agent.assistant", "WARNING"):
            for _ in range(3):
                self.write("Summarize")
        self.assertEqual(len(self.engine.read), 2 + 3)

    def test_the_title_says_when_it_arrived(self):
        for number, days in enumerate((2, 1, 0)):
            self.email(str(number), ago=timedelta(days=days))
        self.write("Summarize")
        before, yesterday, today = (f"{NOW - timedelta(days=days):%A %d %B}" for days in (2, 1, 0))
        time = f"at {NOW:%H:%M}"
        expected = [
            f"Received on {before} {time}",
            f"Received yesterday, {yesterday}, {time}",
            f"Received today, {today}, {time}",
        ]
        self.assertEqual(self.claude.titles, [expected])

    def test_an_email_sent_twice_counts_once(self):
        self.email("Same", ago=timedelta(hours=2))
        self.email("Other", ago=timedelta(hours=1))
        self.email("Same")
        self.write("Summarize")
        self.assertEqual([text.rpartition("\n")[2] for text in self.claude.texts[0]], ["Other", "Same"])

    def test_old_emails_stay_in_the_inbox(self):
        self.email("old", ago=RECENT + timedelta(minutes=5))
        self.email("recent", ago=RECENT - timedelta(minutes=5))
        self.write("Summarize")
        self.assertEqual([text.rpartition("\n")[2] for text in self.claude.texts[0]], ["recent"])

    def test_only_the_latest_emails(self):
        for number in range(AT_MOST + 1):
            self.email(f"number {number}", ago=timedelta(minutes=60 - number))
        self.write("Summarize")
        texts = [text.rpartition("\n")[2] for text in self.claude.texts[0]]
        self.assertEqual(texts, [f"number {number}" for number in range(1, AT_MOST + 1)])

    def test_an_email_that_cannot_be_masked_is_left_out_and_the_owner_knows(self):
        self.email("Bonjour", sender="Ann Lee", subject="Bonjour")
        self.email("Hello", sender="Ben Fox")
        with self.assertLogs("agent.assistant", "WARNING"):
            answer = self.write("Summarize")
        self.assertEqual(self.claude.texts, [["From: [NAME_1]\nSubject: Hello\n\nHello"]])
        self.assertIn("⚠️ Not read, because I could not mask it: «Bonjour», from Ann Lee", answer)
        self.assertNotIn("⚠️", self.write("And now?"))

    def test_without_the_engine_nothing_goes_to_claude(self):
        self.email("Hello")
        self.engine.works = False
        with self.assertLogs("agent.assistant", "WARNING"):
            self.assertIn("nothing goes to Claude", self.write("Summarize"))
        self.assertEqual(self.claude.requests, [])
        self.engine.works = True
        self.write("Summarize")
        self.assertEqual(len(self.claude.texts[0]), 1)

    def test_a_request_that_cannot_be_masked_does_not_go(self):
        self.email("Hello")
        with self.assertLogs("agent.assistant", "WARNING"):
            self.assertIn("English and Italian only", self.write("Bonjour!"))
        self.assertEqual(self.claude.requests, [])

    def test_known_troubles_have_their_own_words(self):
        with self.assertLogs("agent.assistant", "WARNING"):
            self.inbox.problem = Unavailable("500")
            self.assertIn("I cannot read your emails", self.write("Summarize"))
            self.inbox.problem = None
            self.claude.says = NoAnswer("busy")
            self.assertIn("Claude does not answer", self.write("Summarize"))
            self.claude.says = Declined("refusal")
            self.assertIn("Claude did not want to", self.write("Summarize"))

    def test_a_trouble_lasts_until_the_next_message(self):
        self.claude.says = NoAnswer("busy")
        with self.assertLogs("agent.assistant", "WARNING"):
            self.write("Summarize")
        self.assertEqual(self.assistant.trouble, "no answer")
        self.write("ping")
        self.assertIsNone(self.assistant.trouble)

    def test_if_claude_does_not_answer_the_next_request_brings_the_emails_again(self):
        self.email("Hello")
        self.claude.says = NoAnswer("busy")
        with self.assertLogs("agent.assistant", "WARNING"):
            self.write("Summarize")
        self.claude.says = "OK"
        self.write("Summarize")
        self.assertEqual(self.claude.texts[0], self.claude.texts[1])
        self.assertEqual(self.claude.titles[0], self.claude.titles[1])

    def test_an_unexpected_problem_gets_an_answer_and_stays_out_of_the_log(self):
        self.claude.says = ZeroDivisionError("the secret of Ann Lee")
        with self.assertLogs("agent.assistant", "ERROR") as logs:
            self.assertIn("Something went wrong", self.write("Summarize"))
        self.assertIn("ZeroDivisionError", logs.output[0])
        self.assertIn("test_assistant.py", logs.output[0])
        self.assertNotIn("secret", logs.output[0])

    def test_what_somebody_else_wrote_is_not_a_request(self):
        self.email("Hello")
        for text in ("Summarize", "review off", "ping"):
            self.assertIn("Somebody else wrote this", self.write(text, forwarded=True))
        self.assertEqual((self.claude.requests, self.engine.read), ([], []))


class WithReview(Case):
    review = True

    def test_it_asks_the_owner_first(self):
        self.email("See you on Tuesday")
        said = self.write("Summarize")
        self.assertIn("nothing has gone to Claude yet", said)
        for line in ("New emails: 1", "Names and personal data hidden: 2", "Hidden because in doubt: «Tuesday»"):
            self.assertIn(line, said.splitlines())
        self.assertEqual(self.claude.requests, [])
        self.claude.says = "[NAME_1] comes on [HIDDEN_1]."
        self.assertTrue(self.write("yes").startswith("Ann Lee comes on Tuesday."))
        self.assertEqual(self.claude.texts, [["From: [NAME_1]\nSubject: Hello\n\nSee you on [HIDDEN_1]"]])
        self.assertIn("nothing waiting", self.write("yes"))
        self.assertEqual(len(self.claude.requests), 1)

    def test_it_asks_to_wait_only_when_claude_starts_reading(self):
        self.write("Summarize")
        self.write("yes")
        self.email("One")
        self.write("Summarize")
        self.write("no")
        self.write("Summarize")
        self.assertEqual(self.at_once, [])
        self.write("yes")
        self.assertEqual(len(self.at_once), 1)
        self.assertEqual(len(self.claude.requests), 2)

    def test_no_doubts(self):
        self.assertIn("Hidden because in doubt: none", self.write("Summarize").splitlines())

    def test_no_means_no(self):
        self.write("Summarize")
        self.assertIn("nothing went to Claude", self.write("no"))
        self.assertIn("nothing waiting", self.write("yes"))
        self.assertEqual(self.claude.requests, [])

    def test_the_owner_can_look_before_deciding(self):
        self.email("Hello")
        self.write("Summarize for Ben Fox")
        shown = self.write("show")
        self.assertIn("what Claude would see", shown)
        self.assertIn("From: [NAME_1]\nSubject: Hello\n\nHello", shown)
        self.assertIn("Summarize for [NAME_2]", shown)
        self.assertEqual(self.claude.requests, [])
        self.write("yes")
        self.assertEqual(self.claude.requests, ["Summarize for [NAME_2]"])

    def test_what_is_waiting_comes_before_what_claude_has_seen(self):
        self.write("First")
        self.write("yes")
        self.write("Second")
        self.assertIn("Second", self.write("show"))
        self.write("no")
        shown = self.write("show")
        self.assertIn("what Claude saw", shown)
        self.assertIn("First", shown)

    def test_a_new_request_takes_the_place_of_the_one_waiting(self):
        self.write("First")
        self.write("Second")
        self.write("yes")
        self.assertEqual(self.claude.requests, ["Second"])

    def test_nothing_is_left_waiting_after_a_trouble(self):
        self.write("First")
        self.engine.works = False
        with self.assertLogs("agent.assistant", "WARNING"):
            self.write("Second")
        self.assertIn("nothing waiting", self.write("yes"))
        self.assertEqual(self.claude.requests, [])

    def test_the_answer_is_in_the_language_of_the_request(self):
        self.write("Riassumi le email")
        self.assertIn("🎭 Mascherato", self.write("ok"))
        self.assertEqual(self.claude.languages, ["it"])
        self.write("Summarize the emails")
        self.assertIn("🎭 Masked", self.write("sì"))
        self.assertEqual(self.claude.languages, ["it", "en"])


class Commands(Case):
    def test_ping(self):
        for text in ("ping", "Ping", " PING! ", "ping.", "ping\n", "«ping»"):
            with self.subTest(text=text):
                self.assertEqual(self.write(text), "pong")

    def test_show_repeats_what_claude_saw(self):
        self.assertIn("has not seen anything yet", self.write("show"))
        self.email("I am Ann Lee")
        self.claude.says = "[NAME_1] says who they are."
        self.write("Who is Ann Lee?")
        shown = self.write("Show!")
        for piece in ("From: [NAME_1]", "I am [NAME_1]", "Who is [NAME_1]?", "[NAME_1] says who they are."):
            self.assertIn(piece, shown)
        for word in PERSONAL:
            self.assertNotIn(word, shown)
        self.write("Thanks")
        shown = self.write("show")
        self.assertIn("(No new emails: Claude already had the others.)", shown)
        self.assertNotIn("From:", shown)

    def test_show_works_even_if_claude_did_not_answer(self):
        self.claude.says = NoAnswer("busy")
        with self.assertLogs("agent.assistant", "WARNING"):
            self.write("Summarize")
        self.assertIn("Summarize", self.write("show"))

    def test_the_owner_chooses_the_review_once_and_for_all(self):
        commands = {"review on": True, "Review off.": False, "controllo sì": True, "controllo no": False}
        for text, review in commands.items():
            with self.subTest(text=text):
                self.write(text)
                self.assertEqual((self.memory.review, Memory(self.file).review), (review, review))
                self.write("Summarize")
                self.assertEqual(bool(self.claude.requests), not review)
                self.claude.requests.clear()

    def test_the_first_time_there_is_a_review(self):
        self.assertTrue(Memory(self.file).review)

    def test_help_in_two_languages(self):
        for text in ("help", "", " \n"):
            self.assertIn("Summarize today's emails", self.write(text))
        self.assertIn(f"the last {RECENT.days} days, {AT_MOST} at most", self.write("help"))
        self.assertIn("Riassumi le email di oggi", self.write("Aiuto"))

    def test_a_short_request_keeps_the_language_of_the_conversation(self):
        for text in ("Stefano?", "Riassumi le email", "Stefano?", "show", "Stefano?", "vedi", "Stefano?"):
            self.write(text)
        self.assertEqual(self.claude.languages, ["en", "it", "it", "en", "it"])


if __name__ == "__main__":
    unittest.main()
