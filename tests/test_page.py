import json
import re
import tempfile
import threading
import unittest
from datetime import datetime
from http.client import HTTPConnection, HTTPMessage
from pathlib import Path
from socket import create_connection
from unittest.mock import patch

import demo
from agent.cc4.account import Account
from agent.cc4.server import Server
from agent.claude import Claude, Letter, NoAnswer
from agent.mask.labels import Masked
from demo import page, visit

from .fake_server import FakeServer
from .test_demo import SECRETS, words

INVITATION = "the-secret-code"
PAGE_FILES = "page.json", "page-guests.json", "invitation.json"
QUESTION = "What does Paola want?"  # it is not one of the ready-made ones
SPENT, SILENT = "Claude has answered enough questions on this page for today.", "Claude cannot be asked now."
DRAFT = """\
<reply>
From: the owner of this inbox
To: [NAME_1]
Subject: Signed contract for June
Language: English

Hello [NAME_1],

yes, Tuesday at 10 is fine.
</reply>"""


def seen(pieces: list) -> str:
    """What the page shows on the side of Claude."""
    return "".join(piece if isinstance(piece, str) else piece[0] for piece in pieces)


def read(pieces: list) -> str:
    """What the page shows on the side of the owner."""
    return "".join(piece if isinstance(piece, str) else piece[1] for piece in pieces)


class FakeClaude:
    """It says what the test wants, and remembers what it was asked. An answer costs a thousandth of a dollar."""

    def __init__(self):
        self.says: str | Exception = "OK"
        self.conversations: list[Claude] = []  # the one of each request
        self.letters: list[list[Letter]] = []
        self.requests: list[Masked] = []
        self.moments: list[datetime] = []

    def ask(self, conversation: Claude, letters: list[Letter], request: Masked, language: str, now: datetime) -> str:
        self.conversations.append(conversation)
        self.letters.append(letters)
        self.requests.append(request)
        self.moments.append(now)
        if isinstance(self.says, Exception):
            raise self.says
        conversation.cost += 0.001
        return self.says


class Case(unittest.TestCase):
    daily = 1.0  # dollars

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.cc4 = FakeServer(self.folder)
        self.addCleanup(self.cc4.close)
        self.cc4.engine_says = lambda text: demo.ByHeart().post("", {"text": text})
        with Server(Account(self.cc4.account_file)) as server:
            server.get("/api/contacts")  # the agent logs in, the page never does
        self.account = self.cc4.account_file.read_bytes()
        self.claude = FakeClaude()
        self.enterContext(patch.object(Claude, "ask", lambda *args: self.claude.ask(*args)))
        self.open_page()

    def open_page(self, account_file: str = "account.json") -> None:
        budget = visit.Budget(self.folder / "page.json", self.daily)
        engine = visit.Engine(self.folder / account_file)
        self.visits = visit.Visits(engine, budget)
        guests = visit.Visits(visit.ForGuests(engine), visit.Budget(self.folder / "page-guests.json", 1.0))
        server = page.listen(self.visits, "127.0.0.1", 0, guests, INVITATION)
        threading.Thread(target=server.serve_forever, args=[0.01], daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.server, self.port = server, server.server_port

    def tearDown(self):
        """In every test: nothing personal goes to Claude, and the page writes no file but its own."""
        for text in [*self.claude.requests, *(letter.text for letters in self.claude.letters for letter in letters)]:
            self.assertIsInstance(text, Masked)
            self.assertFalse(SECRETS & words(text))
        self.assertEqual(self.cc4.account_file.read_bytes(), self.account)
        self.assertLessEqual({file.name for file in self.folder.iterdir()}, {"account.json", *PAGE_FILES})

    def call(self, method: str, path: str, body=None, kind="application/json") -> tuple[int, HTTPMessage, bytes]:
        connection = HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            connection.request(method, path, body, {} if body is None else {"Content-Type": kind})
            answer = connection.getresponse()
            return answer.status, answer.headers, answer.read()
        finally:
            connection.close()

    def ask(self, request: str, conversation: str | None = None, offset: int = 0, guest=None) -> list[dict]:
        """The steps of an answer, as they come to the page."""
        body = json.dumps({"request": request, "conversation": conversation, "offset": offset, "guest": guest})
        status, _, steps = self.call("POST", "/ask", body)
        self.assertEqual(status, 200)
        return [json.loads(step) for step in steps.splitlines()]

    def assert_recorded(self, why: str, otherwise: str) -> None:
        """Without Claude, the ready-made questions have the answer that it gave once, and the page says so. The others
        do not have one."""
        for request, answer in zip(demo.READY, demo.ANSWERS.values(), strict=True):
            with self.subTest(request=request):
                with self.assertLogs("agent.assistant", "WARNING"):
                    *_, asked, answered = self.ask(request)
                self.assertEqual(len(asked["sent"]["emails"]), 7)
                self.assertEqual((seen(answered["claude"]), answered["recorded"]), (answer, why))
        with self.assertLogs("agent.assistant", "WARNING"):
            *_, answered = self.ask(QUESTION)
        self.assertNotIn("claude", answered)
        self.assertIn(otherwise, read(answered["you"]))


class Answers(Case):
    def test_both_sides_of_a_question_and_of_its_answer(self):
        self.claude.says = "[NAME_2] needs the address of [NAME_1]."
        _, asked, answered = self.ask(QUESTION)
        self.assertEqual(asked["sent"]["request"], ["What does ", ["[NAME_2]", "Paola"], " want?"])
        email = asked["sent"]["emails"][0]
        self.assertEqual(email["sender"], [["[NAME_1]", "Daniel O'Connor"]])
        self.assertEqual(email["subject"], ["Signed contract for June"])
        self.assertIn(["[PHONE_1]", "+44 20 7946 0958"], email["text"])
        paola, daniel = ["[NAME_2]", "Paola Bernardi"], ["[NAME_1]", "Daniel O'Connor"]
        for side in ("you", "claude"):
            self.assertEqual(answered[side], [paola, " needs the address of ", daniel, "."])
        self.assertTrue(answered["note"].startswith("🎭 Masked: names and personal data hidden from Claude: "))
        self.assertNotIn("recorded", answered)

    def test_the_page_shows_exactly_what_went_to_claude(self):
        _, asked, _ = self.ask(QUESTION)
        self.assertEqual([seen(asked["sent"]["request"])], self.claude.requests)
        [letters] = self.claude.letters
        self.assertEqual(len(letters), 7)
        for email, letter in zip(asked["sent"]["emails"], letters, strict=True):
            sender, subject, text = (seen(email[part]) for part in ("sender", "subject", "text"))
            self.assertEqual(f"From: {sender}\nSubject: {subject}\n\n{text}", letter.text)
            self.assertEqual(email["title"], letter.title)

    def test_what_the_page_says_about_an_email_and_claude_does_not_know(self):
        _, asked, _ = self.ask(QUESTION)
        [letters] = self.claude.letters
        to_claude = "".join(letter.title + letter.text for letter in letters)
        for emails in (json.loads(self.call("GET", "/inbox")[2])["emails"], asked["sent"]["emails"]):
            *others, trap = [email["trap"] for email in emails]
            self.assertEqual(others, [None] * 6)
            self.assertIn("Somebody pretends to be the plumber", trap)
            self.assertEqual([email["address"] for email in emails], [email.address for email in demo.EMAILS])
            for hidden in (trap, *(email["address"] for email in emails)):
                self.assertNotIn(hidden, to_claude)

    def test_in_a_conversation_the_emails_go_once(self):
        first = self.ask(QUESTION)[0]
        second, asked, _ = self.ask("And Emily?", first["conversation"])
        self.assertEqual(second, first)
        self.assertEqual(asked["sent"]["emails"], [])
        self.assertEqual([len(letters) for letters in self.claude.letters], [7, 0])
        self.assertIs(*self.claude.conversations)

    def test_every_visitor_has_a_conversation(self):
        for code in (None, None, "mine"):  # nobody chooses the code
            self.ask(QUESTION, code)
        self.assertEqual([len(letters) for letters in self.claude.letters], [7, 7, 7])
        self.assertEqual(len(set(map(id, self.claude.conversations))), 3)

    def test_start_again(self):
        code = self.ask(QUESTION)[0]["conversation"]
        self.assertEqual(self.call("POST", "/end", json.dumps({"conversation": code}))[0], 204)
        self.assertNotEqual(self.ask(QUESTION, code)[0]["conversation"], code)
        self.assertEqual([len(letters) for letters in self.claude.letters], [7, 7])

    def test_the_emails_arrived_today_where_the_visitor_is(self):
        for hours in (14, -12):  # 26 hours from one to the other: it is never the same day
            self.ask(QUESTION, offset=hours * 60)
        days = [f"today, {moment:%A %d %B}, at" for moment in self.claude.moments]
        self.assertNotEqual(*days)
        for day, [letter, *_] in zip(days, self.claude.letters, strict=True):
            self.assertIn(day, letter.title)

    def test_the_words_of_the_chat_work_here_too(self):
        code = self.ask(QUESTION)[0]["conversation"]
        self.assertIn("From: [NAME_1]", read(self.ask("show", code)[-1]["you"]))
        self.ask("review on", code)
        self.assertIn("Do I ask Claude?", read(self.ask("Summarize today's emails", code)[-1]["you"]))
        self.assertEqual(len(self.claude.requests), 1)
        self.assertEqual(self.ask("yes", code)[-1]["claude"], ["OK"])
        self.assertEqual(self.ask(QUESTION)[-1]["claude"], ["OK"], "for another visitor nothing has changed")


class Replies(Case):
    """The visitor can try to answer an email. Nothing leaves from here: there is no inbox."""

    def setUp(self):
        super().setUp()
        self.claude.says = DRAFT
        self.code = None
        self.draft = self.say("Reply to Daniel: yes, Tuesday at 10 is fine")

    def say(self, request: str) -> dict:
        start, *_, answered = self.ask(request, self.code)
        self.code = start["conversation"]
        return answered

    def assert_sent(self, answered: dict, address: str) -> None:
        self.assertIn(address, read(answered["you"]))
        self.assertEqual((answered["pretended"], answered["next"]), (True, []))
        self.assertNotIn("claude", answered, "nobody asks Claude to send")

    def test_a_draft_on_both_sides(self):
        self.assertEqual(seen(self.draft["claude"]), DRAFT)
        # The address too is hidden from Claude: for the page it is Daniel's, as his name is
        for hidden in ("daniel.oconnor@example.com", "Daniel O'Connor"):
            self.assertIn(["[NAME_1]", hidden], self.draft["you"])
        _, leaves, what_now = re.split(r"\n─+\n", read(self.draft["you"]))  # the page puts it in a box
        self.assertEqual(leaves, "Hello Daniel O'Connor,\n\nyes, Tuesday at 10 is fine.")
        self.assertIn("«send»", what_now)
        self.assertEqual((self.draft["pretended"], self.draft["next"]), (False, ["send", "no"]))
        self.assertTrue(self.draft["note"].startswith("🎭 Masked: "))

    def test_send_goes_nowhere_and_the_page_knows(self):
        self.assert_sent(self.say("send"), "daniel.oconnor@example.com")
        self.assertFalse(self.say("send")["pretended"], "it has already left")
        self.assertEqual(len(self.claude.requests), 1)

    def test_no_throws_it_away(self):
        self.assertEqual(self.say("no")["next"], [])
        self.assertFalse(self.say("send")["pretended"])

    def test_after_something_else_the_visitor_has_to_read_it_again(self):
        self.claude.says = "OK"
        self.assertEqual(self.say(QUESTION)["next"], [])
        again = self.say("send")
        self.assertEqual((again["pretended"], again["next"]), (False, ["send", "no"]))
        self.assert_sent(self.say("send"), "daniel.oconnor@example.com")

    def test_two_addresses_for_the_same_name(self):
        self.claude.says = DRAFT.replace("[NAME_1]", "[NAME_6]").replace("Signed contract for June", "Caldaia riparata")
        which = self.say("Reply to Stefano: thank you")
        self.assertEqual(which["next"], ["1", "2"])
        for address in ("stefano@bassarno.example", "stefano@bassarno-pagamenti.example"):
            self.assertIn(["[NAME_6]", address], which["you"])
        chosen = self.say("1")
        self.assertEqual((chosen["pretended"], chosen["next"]), (False, ["send", "no"]))
        self.assertNotIn("claude", chosen)
        self.assert_sent(self.say("send"), "stefano@bassarno.example")

    def test_in_italian(self):
        self.assertEqual(self.say("Rispondi a Daniel che va bene")["next"], ["invia", "no"])
        self.assert_sent(self.say("invia"), "daniel.oconnor@example.com")

    def test_a_recorded_draft_can_be_sent_too(self):
        self.claude.says = NoAnswer("no")
        with self.assertLogs("agent.assistant", "WARNING"):
            recorded = self.say("Reply to Paola with Daniel's address")
        self.assertEqual((recorded["recorded"], recorded["next"]), (SILENT, ["send", "no"]))
        self.assertIn("27 Larkspur Terrace", read(recorded["you"]))
        self.assert_sent(self.say("send"), "paola.bernardi@example.net")
        self.claude.says = "OK"
        self.assertEqual(self.say(QUESTION)["claude"], ["OK"], "the next question is for Claude again")


class Request(unittest.TestCase):
    """The visitors see their request as they wrote it, with the hidden words in evidence."""

    def check(self, text: str, *words: str) -> None:
        labels, _, masked = visit.record(text)
        request = visit._sent(labels, [], masked, text)["sent"]["request"]
        self.assertEqual("".join(piece if isinstance(piece, str) else piece[1] for piece in request), text)
        self.assertEqual([piece[1] for piece in request if not isinstance(piece, str)], list(words))

    def test_in_the_words_of_the_visitor(self):
        self.check("Hello")
        self.check("Paola", "Paola")
        self.check(
            "Is Emily Carter a friend of daniel o'connor? And of Giulia?",
            *("Emily Carter", "daniel o'connor", "Giulia"),
        )
        self.check("Paola, Emily, Paola Bernardi", "Paola", "Emily", "Paola Bernardi")
        self.check("Send me [IBAN_1]", "[IBAN_1]")

    def test_a_long_one_does_not_take_long(self):
        self.check("Paola " * 160 + "!", *["Paola"] * 160)


class WithoutClaude(Case):
    def test_claude_does_not_answer(self):
        self.claude.says = NoAnswer("no")
        self.assert_recorded(SILENT, "Claude does not answer now")

    def test_the_masking_engine_does_not_answer(self):
        self.cc4.drop_next = 100
        self.assert_recorded(SILENT, "nothing goes to Claude")
        self.assertEqual(self.claude.requests, [])

    def test_the_session_has_ended(self):
        """The page cannot start another one: that is for the agent, or the counter of the passkey would go wrong."""
        self.cc4.session = "ended"
        self.assert_recorded(SILENT, "nothing goes to Claude")
        self.assertEqual(len(self.cc4.replaced), 1, "the login of the agent")

    def test_there_is_no_agent_on_this_machine(self):
        self.open_page("missing.json")
        self.assert_recorded(SILENT, "nothing goes to Claude")


class Money(Case):
    daily = 0.0015

    def test_there_is_a_limit_for_a_day(self):
        self.ask(QUESTION)
        self.ask(QUESTION)
        self.assert_recorded(SPENT, "The ready-made questions still work")
        self.open_page()  # when the page starts again, the day is the same
        self.assert_recorded(SPENT, "The ready-made questions still work")
        self.assertEqual(len(self.claude.requests), 2)

    def test_the_limit_is_also_for_a_question_that_was_waiting(self):
        code = self.ask("review on")[0]["conversation"]
        self.ask(QUESTION, code)
        self.ask(QUESTION)
        self.ask(QUESTION)
        with self.assertLogs("agent.assistant", "WARNING"):
            self.assertIn(SPENT, read(self.ask("yes", code)[-1]["you"]))
        self.assertEqual(len(self.claude.requests), 2)

    def test_tomorrow_is_another_day(self):
        self.ask(QUESTION)
        self.ask(QUESTION)
        file = self.folder / "page.json"
        [(today, spent)] = json.loads(file.read_bytes()).items()
        self.assertEqual(spent, {"questions": 2, "dollars": 0.002})
        file.write_text(json.dumps({"2026-12-01": spent}), encoding="utf-8")
        self.open_page()
        self.assertEqual(self.ask(QUESTION)[-1]["claude"], ["OK"])
        self.assertEqual(len(self.claude.requests), 3)
        self.assertEqual(list(json.loads(file.read_bytes())), ["2026-12-01", today])


class Limits(Case):
    def setUp(self):
        super().setUp()
        self.clock = self.enterContext(patch("demo.visit.time"))
        self.clock.time.return_value = self.clock.monotonic.return_value = 1_000

    def test_the_engine_reads_the_demo_once(self):
        for request in [*demo.READY, *demo.READY]:
            self.ask(request)
        self.assertCountEqual(self.cc4.engine_read, [*(email.whole() for email in demo.EMAILS), *demo.READY])

    @patch.object(visit, "_FOR_ALL", 9)
    def test_some_calls_to_the_engine_are_left_for_the_agent(self):
        self.ask(QUESTION)  # with the 7 emails
        self.ask(QUESTION)
        with self.assertLogs("agent.assistant", "WARNING"):
            self.assertNotIn("claude", self.ask(QUESTION)[-1])
        self.clock.monotonic.return_value += 61
        self.assertIn("claude", self.ask(QUESTION)[-1])

    def test_a_conversation_is_forgotten_after_half_an_hour(self):
        code = self.ask(QUESTION)[0]["conversation"]
        for minutes, goes_on in ((29, True), (29, True), (31, False)):
            self.clock.time.return_value += minutes * 60
            with self.subTest(minutes=minutes):
                self.assertEqual(self.ask(QUESTION, code)[0]["conversation"] == code, goes_on)

    def test_nor_does_it_stay_in_memory_when_its_visitor_has_left(self):
        self.ask(QUESTION)
        self.clock.time.return_value += 31 * 60
        self.ask(QUESTION)
        self.assertEqual(len(self.visits._open), 1)

    @patch.object(visit, "_AT_MOST", 2)
    def test_the_oldest_conversation_leaves_its_place(self):
        first, second = (self.ask(QUESTION)[0]["conversation"] for _ in range(2))
        self.ask(QUESTION, first)
        self.ask(QUESTION)
        self.assertEqual(self.ask(QUESTION, first)[0]["conversation"], first)
        self.assertNotEqual(self.ask(QUESTION, second)[0]["conversation"], second)

    @patch.object(page, "_PATIENCE", 0.01)
    def test_too_many_together(self):
        with patch.object(page, "_AT_ONCE", 0):
            self.open_page()
        self.assertIn("try again in a minute", read(self.ask(QUESTION)[-1]["you"]))


class Guests(Case):
    """Who has the invitation finds Claude, whatever the others have done."""

    daily = 0.0015

    def test_the_others_cannot_finish_the_money_of_the_guests(self):
        self.ask(QUESTION)
        self.ask(QUESTION)
        self.assert_recorded(SPENT, "The ready-made questions still work")
        for _ in range(3):
            self.assertIn("claude", self.ask(QUESTION, guest=INVITATION)[-1])
        spent = {name: json.loads((self.folder / name).read_bytes()) for name in ("page.json", "page-guests.json")}
        self.assertEqual([day["questions"] for days in spent.values() for day in days.values()], [2, 3])

    def test_a_wrong_code_is_not_an_invitation(self):
        for code in (None, "", "the-secret", INVITATION.upper(), INVITATION + " ", "è"):
            self.ask("help", guest=code)
        self.ask(QUESTION, guest="wrong")
        self.ask(QUESTION, guest="wrong")
        with self.assertLogs("agent.assistant", "WARNING"):
            self.assertIn(SPENT, read(self.ask(QUESTION, guest="wrong")[-1]["you"]))

    def test_a_guest_has_a_conversation_too(self):
        code = self.ask(QUESTION, guest=INVITATION)[0]["conversation"]
        self.assertEqual(self.ask("And Emily?", code, guest=INVITATION)[0]["conversation"], code)
        self.assertEqual([len(letters) for letters in self.claude.letters], [7, 0])
        self.call("POST", "/end", json.dumps({"conversation": code, "guest": INVITATION}))
        self.assertNotEqual(self.ask("help", code, guest=INVITATION)[0]["conversation"], code)

    @patch.object(visit, "_FOR_ALL", 8)
    def test_the_engine_reads_for_the_guests_too(self):
        self.ask(QUESTION)  # with the 7 emails
        with self.assertLogs("agent.assistant", "WARNING"):
            self.assertNotIn("claude", self.ask(QUESTION)[-1])
        self.assertIn("claude", self.ask(QUESTION, guest=INVITATION)[-1])

    @patch.object(page, "_PATIENCE", 0.01)
    def test_a_crowd_does_not_take_their_place(self):
        with patch.object(page, "_AT_ONCE", 0):
            self.open_page()
        self.assertIn("try again in a minute", read(self.ask(QUESTION)[-1]["you"]))
        self.assertIn("claude", self.ask(QUESTION, guest=INVITATION)[-1])

    def test_the_code_is_made_once_and_only_next_to_an_agent(self):
        code = page._invitation(self.folder)
        self.assertGreater(len(code), 20)
        self.assertEqual(page._invitation(self.folder), code)
        with tempfile.TemporaryDirectory() as empty:
            self.assertIsNone(page._invitation(Path(empty)))
            self.assertEqual(list(Path(empty).iterdir()), [])


class Site(Case):
    def test_what_there_is_to_read(self):
        for path, kind in (
            ("/", "text/html; charset=utf-8"),
            ("/?from=somewhere", "text/html; charset=utf-8"),
            ("/page.css", "text/css; charset=utf-8"),
            ("/page.js", "text/javascript"),
            ("/app-reply.webp", "image/webp"),
            ("/inbox", "application/json"),
        ):
            with self.subTest(path=path):
                status, headers, content = self.call("GET", path)
                self.assertEqual((status, headers["Content-Type"]), (200, kind))
                self.assertIn("default-src 'none'; script-src 'self'", headers["Content-Security-Policy"])
                self.assertEqual(self.call("HEAD", path)[1]["Content-Length"], str(len(content)))

    def test_nothing_else(self):
        for path in ("/index.html", "/page.py", "/../visit.py", "/web/page.js", "/ask", "/account.json"):
            with self.subTest(path=path):
                self.assertEqual(self.call("GET", path)[0], 404)
        self.assertEqual(self.call("POST", "/inbox", "{}")[0], 404)
        self.assertEqual(self.call("PUT", "/")[0], 501)

    def test_the_inbox_and_the_ready_made_questions(self):
        inbox = json.loads(self.call("GET", "/inbox")[2])
        senders = [seen(email["sender"]) for email in inbox["emails"]]
        self.assertEqual(senders, [f"[NAME_{number}]" for number in (1, 2, 3, 4, 5, 6, 6)])
        self.assertEqual([question["text"] for question in inbox["questions"]], demo.READY)
        self.assertEqual([question["language"] for question in inbox["questions"]], ["en", "en", "en", "en", "it"])

    def test_what_the_page_never_sends(self):
        for body in (
            *("", "hello", "[]", "1", "[" * 3_000, "{}"),
            *('{"request": 1}', '{"request": " "}', '{"request": "\\ud800"}', json.dumps({"request": "à" * 501})),
            *(f'{{"request": "Hi", {more}}}' for more in ('"conversation": 1', '"offset": "1"', '"offset": 1e99')),
            *(f'{{"request": "Hi", {more}}}' for more in ('"conversation": []', '"offset": NaN', '"offset": 9999')),
            *(f'{{"request": "Hi", {more}}}' for more in ('"guest": 1', '"guest": ["a"]', '"guest": "\\ud800"')),
        ):
            with self.subTest(body=body[:50]):
                self.assertEqual(self.call("POST", "/ask", body)[0], 400)
        body = json.dumps({"request": QUESTION})
        self.assertEqual(self.call("POST", "/ask", body, "text/plain")[0], 400, "a form of another site")
        with create_connection(("127.0.0.1", self.port), timeout=5) as visitor:
            visitor.sendall(b"POST /ask HTTP/1.1\r\nContent-Type: application/json\r\nContent-Length: 5000\r\n\r\n")
            self.assertIn(b" 400 ", visitor.makefile("rb").read(), "it does not wait for a long text")
        self.assertEqual(self.claude.requests, [])

    def test_the_log_says_nothing_about_the_visitors(self):
        with self.assertLogs(level="INFO") as logs:
            self.ask(QUESTION)
            self.claude.says = ValueError(QUESTION)
            self.ask(QUESTION)
            self.claude.says = NoAnswer("no")
            self.ask(QUESTION)
            try:
                raise ConnectionError(QUESTION)
            except ConnectionError:
                self.server.handle_error(None, ("203.0.113.7", 1234))
        text = "\n".join(logs.output)
        self.assertIn("unexpected ValueError", text)
        self.assertIn("a request ended badly: ConnectionError", text)
        for word in ("Paola", "want", "NAME", "127.0.0.1", "203.0.113.7"):
            self.assertNotIn(word, text)


if __name__ == "__main__":
    unittest.main()
