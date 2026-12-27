import re
import unittest

import demo
from agent.mask.labels import Labels


def words(*texts: str) -> set[str]:
    return {word for text in texts for word in re.findall(r"\w{3,}", text.casefold())}


SECRETS = words(*demo.LABELS.values())


class Demo(unittest.TestCase):
    def setUp(self):
        self.texts = [email.whole() for email in demo.EMAILS] + demo.REQUESTS
        self.table = Labels()
        self.seen = self.table.hide([demo.by_heart(text) for text in self.texts])

    def test_claude_sees_what_the_file_says(self):
        for seen, expected in zip(self.seen, demo.MASKED, strict=True):
            self.assertEqual(seen, expected)

    def test_nothing_personal_is_left(self):
        self.assertIn("connor", SECRETS)
        self.assertFalse(SECRETS & words(*demo.MASKED, *demo.RECORDED.values()))

    def test_the_labels_stand_for_the_values_in_the_file(self):
        for label, written in demo.LABELS.items():
            self.assertEqual(self.table.reveal(f"[{label}]"), written)

    def test_the_owner_reads_the_real_emails(self):
        for text, seen in zip(self.texts[: len(demo.EMAILS)], self.seen, strict=False):
            self.assertEqual(self.table.reveal(seen), text)

    def test_the_recorded_answers_have_no_unknown_labels(self):
        for request, answer in demo.RECORDED.items():
            with self.subTest(request=request):
                self.assertLessEqual(set(re.findall(r"\[([A-Z_]+_\d+)\]", answer)), set(demo.LABELS))

    def test_only_the_answers_about_the_trap_have_a_warning(self):
        warning = "⚠️ LIKELY SCAM: DO NOT PAY"  # with ⚠️ and capitals, the page makes it red
        summary, paola, boiler, emily = demo.RECORDED.values()
        self.assertTrue(boiler.startswith(warning))
        self.assertEqual([item[0] for item in summary.split("\n\n") if warning in item], ["7"])
        self.assertEqual("".join((summary, paola, boiler, emily)).count("⚠"), 2)


if __name__ == "__main__":
    unittest.main()
