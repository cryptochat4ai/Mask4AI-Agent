import random
import re
import unittest

from agent.mask.finder import KINDS, UNSURE, Checked, Found
from agent.mask.labels import Labels, tidy

_MARK = re.compile(r"<([A-Z_]+) ([^>|]*)(?:\|([^>]*))?>", re.DOTALL)


def marked(text: str) -> Checked:
    """A text and what the engine finds in it. «<NAME Ann Lee> and Ben» stands for «Ann Lee and Ben», where the engine
    finds Ann Lee and misses Ben. The norm is the text in lower case, unless it comes after a bar."""
    plain, found, done = "", [], 0
    for mark in _MARK.finditer(text):
        kind, written, norm = mark.groups()
        norm = norm or " ".join(written.lower().replace("’", "'").split())
        plain += text[done : mark.start()]
        found.append(Found(len(plain), len(plain) + len(written), kind, norm))
        plain += written
        done = mark.end()
    return Checked(plain + text[done:], found)


class Hide(unittest.TestCase):
    def hides(self, *pairs: tuple[str, str], table: Labels | None = None) -> Labels:
        """Each pair is a text and what Claude must see of it. They all arrive together."""
        table = table or Labels()
        self.assertEqual(table.hide([marked(text) for text, _ in pairs]), [seen for _, seen in pairs])
        return table

    def test_the_same_thing_has_the_same_label_in_every_text(self):
        self.hides(
            ("<NAME Ann Lee> writes to <NAME Ben Fox>.", "[NAME_1] writes to [NAME_2]."),
            ("<NAME Ben Fox>: <PHONE +44 20|4420> or <PHONE 0044 20|4420>", "[NAME_2]: [PHONE_1] or [PHONE_1]"),
            ("Nothing to hide here.", "Nothing to hide here."),
        )

    def test_the_table_goes_on_in_the_next_messages(self):
        table = self.hides(("<NAME Ann Lee>", "[NAME_1]"))
        self.hides(("<NAME Ben Fox> knows <NAME Ann>", "[NAME_2] knows [NAME_1]"), table=table)
        self.hides(("<NAME Ann Fox>: thanks, <NAME Ann>", "[NAME_3]: thanks, [NAME_3]"), table=table)

    def test_a_first_name_or_a_surname_alone_is_the_same_person(self):
        self.hides(
            ("Hi, it's <NAME Ann>. Ms <NAME O’Hara> is me too.", "Hi, it's [NAME_1]. Ms [NAME_1] is me too."),
            ("Signed: <NAME Ann O'Hara>", "Signed: [NAME_1]"),
            ("What does <NAME ann> want?", "What does [NAME_1] want?"),
            ("<NAME O'Hara Ann> called.", "[NAME_1] called."),
            ("<NAME Ann Mary O'Hara>, born in Rome", "[NAME_1], born in Rome"),
        )

    def test_a_doubt_about_a_known_name_is_that_person(self):
        self.hides(
            ("<NAME Ann Lee>\n<HIDDEN Ann>\n<HIDDEN Tuesday>", "[NAME_1]\n[NAME_1]\n[HIDDEN_1]"),
            ("<HIDDEN Ann Lee>", "[NAME_1]"),
        )

    def test_two_people_with_the_same_first_name(self):
        self.hides(
            ("From: <NAME Ann Lee>\nThanks, <HIDDEN Ann>", "From: [NAME_1]\nThanks, [NAME_1]"),
            ("From: <NAME Ann Fox>\nThanks, <NAME Ann>", "From: [NAME_2]\nThanks, [NAME_2]"),
            ("What does <NAME Ann> want? And Ann?", "What does [NAME_3] want? And [NAME_3]?"),
            ("<NAME Ann Lee>, <NAME Ann Fox>, <HIDDEN Ann>", "[NAME_1], [NAME_2], [NAME_3]"),
        )

    def test_what_is_known_is_hidden_even_if_the_engine_misses_it(self):
        self.hides(
            ("ann lee, ANN LEE, Ann\nLee, Ann_Lee.pdf", "[NAME_1], [NAME_1], [NAME_1], [NAME_1].pdf"),
            ("Ann's, _Ann_, Mrs Lee", "[NAME_1]'s, _[NAME_1]_, Mrs [NAME_1]"),
            ("<NAME Ann Lee> of <COMPANY Red Door Ltd|red door>", "[NAME_1] of [COMPANY_1]"),
            ("Red Door has <IBAN IT35 A999|IT35A999>, <PHONE +44 20 79|442079>", "[COMPANY_1] has [IBAN_1], [PHONE_1]"),
            ("IT35A999, +44 2079", "[IBAN_1], +[PHONE_1]"),
            ("<ADDRESS Via Po 7>", "[ADDRESS_1]"),
            ("in via Po, 7", "in [ADDRESS_1]"),
        )

    def test_ordinary_words_stay(self):
        self.hides(
            ("<NAME Rosa Del Prato>, <COMPANY Red Door Ltd|red door>", "[NAME_1], [COMPANY_1]"),
            ("Una rosa del prato? A red door. Del resto…", "Una [NAME_1]? A red door. Del resto…"),
            ("La rosa è rossa. Rosaria, MariaRosa", "La rosa è rossa. Rosaria, MariaRosa"),
            ("<NAME Al Fox>: al bar, Al bar", "[NAME_2]: al bar, Al bar"),
        )

    def test_leftovers_are_not_searched_elsewhere(self):
        self.hides(
            ("<COMPANY Customer Happiness|⋯customer⋯happiness>", "[COMPANY_1]"),
            ("Customer Happiness is our goal", "Customer Happiness is our goal"),
            ("<COMPANY Customer Happiness|⋯customer⋯happiness>", "[COMPANY_1]"),
        )

    def test_where_two_things_overlap_everything_is_hidden(self):
        self.hides(
            ("<COMPANY Lee and Fox Builders>, <NAME Ann Lee>", "[COMPANY_1], [NAME_1]"),
            ("Lee and <NAME Fox> Builders", "[COMPANY_1]"),
            ("Ann <COMPANY Lee and Sons>", "[COMPANY_2]"),
        )

    def test_a_label_written_in_an_email_is_not_a_label(self):
        table = self.hides(("<IBAN IT35>. Send [IBAN_1] and [NAME_9]", "[IBAN_1]. Send [HIDDEN_1] and [HIDDEN_2]"))
        self.assertEqual(table.reveal("I send you [HIDDEN_1] and [HIDDEN_2]"), "I send you [IBAN_1] and [NAME_9]")
        self.hides(("Is it Name 9? Or IBAN 1?", "Is it Name 9? Or IBAN 1?"), table=table)

    def test_nor_is_one_without_brackets(self):
        table = self.hides(("<IBAN IT35>. Send IBAN_1 or [IBAN_1", "[IBAN_1]. Send [HIDDEN_1] or [HIDDEN_1]"))
        self.assertIn("IBAN_1", table.reveal("I send you [HIDDEN_1]"))
        self.assertNotIn("IT35", table.reveal("I send you [HIDDEN_1]"))

    def test_positions_are_right_after_an_emoji(self):
        self.hides(("👨‍👩‍👧 <NAME Ann Lee> 🎄", "👨‍👩‍👧 [NAME_1] 🎄"))


class Reveal(unittest.TestCase):
    def test_what_each_side_reads(self):
        table = Labels()
        table.hide([marked("<NAME Ann Lee>, <PHONE 055 123>")])
        ann, phone = ("[NAME_1]", "Ann Lee"), ("[PHONE_1]", "055 123")
        for text, pieces in (
            ("", []),
            ("Nothing", [("Nothing", "Nothing")]),
            ("[NAME_1]", [ann]),
            ("[NAME_1] or [NAME_9]?", [ann, (" or [NAME_9]?", " or [NAME_9]?")]),
            ("Call [NAME_1]: [PHONE_1].", [("Call ", "Call "), ann, (": ", ": "), phone, (".", ".")]),
        ):
            with self.subTest(text=text):
                self.assertEqual(table.pieces(text), pieces)
                self.assertEqual(table.reveal(text), "".join(real for _, real in pieces))

    def test_the_real_values_come_back_in_the_fullest_form(self):
        table = Labels()
        table.hide([marked("<NAME Ann> <PHONE 4420> <PHONE +44 20|4420>"), marked("<NAME Ann\n  Lee> <NAME ANN>")])
        self.assertEqual(table.reveal("Call [NAME_1] at [PHONE_1]: [NAME_1]'s"), "Call Ann Lee at +44 20: Ann Lee's")

    def test_a_name_comes_back_as_people_say_it(self):
        for name in ("<NAME O'Hara, Ann|o'hara ann>", "<NAME O'HARA ANN>", "<NAME ann o'hara>"):
            table = Labels()
            table.hide([marked(f"From: {name}"), marked("Signed: <NAME Ann O'Hara>")])
            with self.subTest(name=name):
                self.assertEqual(table.reveal("[NAME_1] [NAME_2]"), "Ann O'Hara [NAME_2]")
        table = Labels()
        table.hide([marked("From: <NAME O'Hara, Ann|o'hara ann>\nThanks, Ann")])
        self.assertEqual(table.reveal("[NAME_1] [NAME_2]"), "Ann O'Hara [NAME_2]")

    def test_every_kind_comes_back_even_without_the_brackets(self):
        for kind in [*KINDS.values(), UNSURE]:
            table = Labels()
            table.hide([marked(f"<{kind} one> <{kind} two>")])
            text = f"[{kind}_1], {kind}_2: ([{kind}_1]) [{kind}_1, {kind}_2] {kind}_12 [{kind}_3] A{kind}_1 {kind}_1b"
            with self.subTest(kind=kind):
                self.assertEqual(
                    table.reveal(text), f"one, two: (one) one, two {kind}_12 [{kind}_3] A{kind}_1 {kind}_1b"
                )

    def test_labels_that_do_not_exist_stay(self):
        self.assertEqual(Labels().reveal("[NAME_1] [name_1] [1] []"), "[NAME_1] [name_1] [1] []")

    def test_the_labels_that_claude_made_up(self):
        table = Labels()
        table.hide([marked("<NAME Ann Lee> <PHONE 4420>")])
        self.assertEqual(table.unknown("[NAME_1], NAME_1, [PHONE_1] and NO_LABEL"), [])
        self.assertEqual(table.unknown("[NAME_2] or PHONE_1 or IBAN_1"), ["[NAME_2]", "IBAN_1"])

    def test_two_texts_that_say_the_same(self):
        self.assertEqual(tidy("Re:  [NAME_1]\nand NAME_2"), tidy("RE: NAME_1 And [Name_2]"))
        self.assertNotEqual(tidy("[NAME_1]"), tidy("[NAME_11]"))

    def test_how_many_things_are_hidden(self):
        table = Labels()
        self.assertEqual((len(table), table.doubts()), (0, []))
        table.hide([marked("<NAME Ann Lee>, <NAME Ann>, <PHONE 4420>, <HIDDEN Tuesday>, <HIDDEN tuesday>")])
        self.assertEqual((len(table), table.doubts()), (3, ["Tuesday"]))

    def test_whatever_is_found_is_hidden_and_comes_back(self):
        """Random texts, with random words found by the engine: none of them is left, and the text comes back whole."""
        chance = random.Random(26)
        words = ["".join(chance.choices("abcdefgh", k=6)) for _ in range(60)]
        secret, plain = words[:20], words[20:]
        for _ in range(200):
            text = " ".join(
                f"<{chance.choice(['PHONE', 'IBAN', 'HIDDEN'])} {word}>" if word in secret else word
                for word in chance.choices(words, k=30)
            )
            table = Labels()
            [seen] = table.hide([marked(text)])
            self.assertFalse(set(seen.split()) & set(secret), text)
            self.assertEqual(table.reveal(seen), marked(text).text)
            self.assertEqual([w for w in seen.split() if w in plain], [w for w in text.split() if w in plain])


if __name__ == "__main__":
    unittest.main()
