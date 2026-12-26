import tempfile
import unittest
from pathlib import Path

from agent.cc4.account import Account
from agent.cc4.server import Server
from agent.mask.finder import LONGEST, Found, NotMasked, find

from .fake_server import FakeServer

TEXT = "Hi, I'm Daniel O’Connor: +44 20 7946 0958"
NAME = {"start": 8, "end": 23, "kind": "NOME", "norm": "daniel o’connor", "source": "modello", "doubt": False}
PHONE = {"start": 25, "end": 41, "kind": "TELEFONO", "norm": "+442079460958", "source": "regola", "doubt": False}


class Finder(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.fake = FakeServer(Path(folder.name))
        self.addCleanup(self.fake.close)
        self.server = self.enterContext(Server(Account(self.fake.account_file)))

    def find(self, *items: dict, text: str = TEXT, **answer) -> list[Found]:
        self.fake.engine_says = {"lang": "en", "other_language": False, "found": list(items), **answer}
        return find(self.server, text)

    def test_the_engine_says_where_the_data_is(self):
        found = self.find(NAME, PHONE)
        self.assertEqual(self.fake.engine_read, [TEXT])
        self.assertEqual([TEXT[item.start : item.end] for item in found], ["Daniel O’Connor", "+44 20 7946 0958"])
        self.assertEqual([item.kind for item in found], ["NAME", "PHONE"])

    def test_two_ways_of_writing_have_one_norm(self):
        straight = {**NAME, "norm": "daniel o'connor"}
        self.assertEqual(self.find(NAME), self.find(straight))
        surname_first = {**NAME, "norm": "o’connor, daniel"}
        self.assertEqual(self.find(surname_first)[0].norm.split(), ["o'connor", "daniel"])
        spaces = {**PHONE, "norm": "44 20 7946 0958"}
        self.assertEqual(self.find(PHONE), self.find(spaces))

    def test_the_plus_belongs_to_the_phone_number(self):
        self.assertEqual(self.find({**PHONE, "start": 26}), self.find(PHONE))
        self.assertEqual(self.find({**PHONE, "start": 0, "end": 2}, text="44")[0].start, 0)

    def test_doubts_and_kinds_never_heard_of_are_hidden_too(self):
        for kind in ("DATO", "SOMETHING NEW"):
            with self.subTest(kind=kind):
                self.assertEqual([item.kind for item in self.find({**NAME, "kind": kind})], ["HIDDEN"])

    def test_an_empty_text_has_nothing_to_hide(self):
        self.assertEqual(self.find(NAME, text=" \n"), [])
        self.assertEqual(self.fake.engine_read, [])

    def test_a_text_too_long_does_not_leave(self):
        with self.assertRaisesRegex(NotMasked, "longer than 6000"):
            self.find(text="a" * (LONGEST + 1))
        self.assertEqual(self.fake.engine_read, [])

    def test_another_language_is_not_masked(self):
        with self.assertRaisesRegex(NotMasked, "language"):
            self.find(other_language=True)

    def test_no_answer_means_not_masked(self):
        self.server.get("/api/contacts")
        for status in (404, 413, 422, 429, 500, 503):
            self.fake.answer_next = (status, {"detail": "no"})
            with self.subTest(status=status), self.assertRaisesRegex(NotMasked, str(status)):
                self.find()
        self.fake.drop_next = 1
        with self.assertRaises(NotMasked):
            self.find()

    def test_an_answer_that_makes_no_sense_means_not_masked(self):
        out_of_the_text = {**PHONE, "end": len(TEXT) + 1}
        for items in ([PHONE, NAME], [NAME, NAME], [out_of_the_text], [{**NAME, "end": 8}], [{**NAME, "start": -1}]):
            with self.subTest(items=items), self.assertRaisesRegex(NotMasked, "no sense"):
                self.find(*items)
        for items in ([{**NAME, "start": None}], [{**NAME, "norm": None}], [{"kind": "NOME"}], ["NOME"]):
            with self.subTest(items=items), self.assertRaisesRegex(NotMasked, "no sense"):
                self.find(*items)
        for answer in (None, [], {}, {"found": []}, {"other_language": False}):
            self.fake.engine_says = answer
            with self.subTest(answer=answer), self.assertRaisesRegex(NotMasked, "no sense"):
                find(self.server, TEXT)


if __name__ == "__main__":
    unittest.main()
