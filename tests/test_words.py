import re
import unittest

from agent.words import COMMANDS, WORDS, language_of, plain


class Words(unittest.TestCase):
    def test_both_languages_say_the_same_things(self):
        english, italian = WORDS["en"], WORDS["it"]
        self.assertEqual(english.keys(), italian.keys())
        for what, said in english.items():
            with self.subTest(what=what):
                self.assertEqual(set(re.findall(r"{\w+}", said)), set(re.findall(r"{\w+}", italian[what])))

    def test_every_command_in_quotes_exists(self):
        for words in WORDS.values():
            for said in words.values():
                for command in re.findall(r"«([^«»{}]+)»", said):
                    with self.subTest(said=said):
                        self.assertIn(command, COMMANDS)

    def test_a_command_with_kind_words_around(self):
        for said, meant in (
            ("  «Send» ", "send"),
            ("Ok, send it, please!", "send it"),
            ("Yes, great, send now", "send"),
            ("Va bene, invia pure, grazie.", "invia"),
            ("OK", "ok"),
            ("Thanks", "thanks"),
            ("No, thanks", "no"),
            ("Yes, Tuesday", "tuesday"),
            ("Send it to Ann", "send it to ann"),
            ("Okay?", "okay"),
            ("👍", "👍"),
            (" ... ", ""),
        ):
            with self.subTest(said=said):
                self.assertEqual(plain(said), meant)

    def test_the_language_of_a_request(self):
        english = "Any news?|What about Paola?|Summarize|Thanks!|Reply to Paola: yes|Details on the boiler|How much?"
        italian = "Novità?|E Paola?|Riassumi|Grazie!|Rispondi a Paola: sì|Il telefono di Emily?|Cos'è successo?"
        for language, requests in (("en", english), ("it", italian), (None, "Paola?|ok|123||email")):
            for request in requests.split("|"):
                with self.subTest(request=request):
                    self.assertEqual(language_of(request), language)


if __name__ == "__main__":
    unittest.main()
