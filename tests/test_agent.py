import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agent import __main__ as program
from agent.answers import HELP, answer
from agent.cc4.chat import Message
from agent.cc4.server import Unreachable
from agent.only_one import only_one
from agent.talk import LONGEST, LONGEST_PAUSE, PAUSE, QUIET, talk

from .fake_server import OWNER, STRANGER, FakeServer


class Answers(unittest.TestCase):
    def test_ping(self):
        for text in ("ping", "Ping", " PING! ", "ping.", "ping\n"):
            with self.subTest(text=text):
                self.assertEqual(answer(Message(1, text, forwarded=False)), "pong")

    def test_anything_else_gets_a_hint(self):
        for text in ("pinging", "ping me later", "", "ciao"):
            with self.subTest(text=text):
                self.assertEqual(answer(Message(1, text, forwarded=False)), HELP)

    def test_forwarded_words_are_not_a_command(self):
        self.assertEqual(answer(Message(1, "ping", forwarded=True)), HELP)


class ScriptedChat:
    """A chat where each look finds what the script says: some messages, or a server that does not answer."""

    def __init__(self, *looks):
        self.looks, self.looked, self.replies, self.now, self.pauses = list(looks), 0, [], 0.0, []
        self.lost_replies = 0

    def new_messages(self):
        found = self.looks[self.looked] if self.looked < len(self.looks) else []
        self.looked += 1
        if found is Unreachable:
            raise Unreachable("no answer")
        for text in found:
            yield Message(self.looked, text, forwarded=False)

    def reply(self, text):
        if self.lost_replies:
            self.lost_replies -= 1
            raise Unreachable("no answer")
        self.replies.append(text)

    def sleep(self, seconds):
        self.pauses.append(seconds)
        self.now += seconds

    def talk(self):
        return talk(self, answer, clock=lambda: self.now, sleep=self.sleep)


class Talk(unittest.TestCase):
    def test_leaves_at_once_when_there_is_nothing(self):
        chat = ScriptedChat([])
        self.assertEqual((chat.talk(), chat.looked, chat.now), (0, 1, 0))

    def test_stays_until_the_owner_is_quiet(self):
        chat = ScriptedChat(["ping"], [], [], ["ping"])
        self.assertEqual(chat.talk(), 2)
        self.assertEqual(chat.replies, ["pong", "pong"])
        last_message = 3 * PAUSE
        self.assertEqual(chat.now, last_message + QUIET + PAUSE)

    def test_leaves_after_the_longest_time(self):
        chat = ScriptedChat(*[["ping"]] * LONGEST)
        chat.talk()
        self.assertEqual(chat.now, LONGEST + PAUSE)

    def test_waits_longer_and_longer_when_the_server_does_not_answer(self):
        chat = ScriptedChat(["ping"], *[Unreachable] * 6, ["ping"])
        with self.assertLogs("agent.talk", "WARNING"):
            self.assertEqual(chat.talk(), 2)
        self.assertEqual(chat.pauses[:8], [2, 4, 8, 16, 32, LONGEST_PAUSE, LONGEST_PAUSE, PAUSE])

    def test_a_lost_reply_does_not_end_the_conversation(self):
        chat = ScriptedChat(["ping"], ["ping"])
        chat.lost_replies = 1
        with self.assertLogs("agent.talk", "WARNING"):
            self.assertEqual(chat.talk(), 1)
        self.assertEqual(chat.replies, ["pong"])

    def test_a_check_without_a_server_ends(self):
        self.assertRaises(Unreachable, ScriptedChat(Unreachable).talk)


class WholeAgent(unittest.TestCase):
    """`python -m agent` against the fake server: real files, real encryption, real requests."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.fake = FakeServer(self.folder)
        self.addCleanup(self.fake.close)
        for change in (
            patch.dict(os.environ, {"MASK4AI_FOLDER": folder.name}),
            patch("agent.talk.QUIET", 0),
            patch("agent.talk.PAUSE", 0.01),
            patch.object(program, "_write_log"),
        ):
            change.start()
            self.addCleanup(change.stop)

    def test_ping_pong(self):
        self.fake.write("Ping!")
        self.fake.write("ping", writer=STRANGER)
        self.assertEqual(program.main(), 0)
        self.assertEqual([reply["text"] for reply in self.fake.replies()], ["pong"])
        self.assertFalse([row for row in self.fake.chats[STRANGER] if row["outgoing"]])

    def test_nothing_to_do(self):
        self.assertEqual(program.main(), 0)
        self.assertEqual(self.fake.replies(), [])

    def test_a_check_with_nothing_new_is_one_request(self):
        program.main()
        self.fake.requests.clear()
        program.main()
        self.assertEqual(self.fake.requests, [f"GET /api/messages?peer={OWNER}&after=0"])

    def test_two_agents_do_not_answer_twice(self):
        self.fake.write("ping")
        with only_one(self.folder / "agent.lock") as alone:
            self.assertTrue(alone)
            self.assertEqual(program.main(), 0)
        self.assertEqual(self.fake.replies(), [])
        program.main()
        self.assertEqual(len(self.fake.replies()), 1)

    def test_known_problems_take_one_line_in_the_log(self):
        program.main()
        for problem in ({"drop_next": 2}, {"answer_next": (403, {"detail": "Not one of your contacts"})}):
            for name, value in problem.items():
                setattr(self.fake, name, value)
            with self.subTest(**problem), self.assertLogs("agent", "ERROR") as logs:
                self.assertEqual(program.main(), 1)
                self.assertEqual([len(line.splitlines()) for line in logs.output], [1])

    def test_without_an_account_it_says_so(self):
        self.fake.account_file.unlink()
        with patch("builtins.print") as said:
            self.assertEqual(program.main(), 1)
        self.assertIn("account.json is missing", said.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
