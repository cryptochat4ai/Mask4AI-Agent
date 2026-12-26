import re
import unittest

import demo
from agent.mask.finder import Checked, Found
from agent.mask.labels import Labels


def engine(text: str) -> Checked:
    """An engine that finds what `emails.toml` lists, and nothing else."""
    found = [
        Found(*match.span(), label.rpartition("_")[0], written.lower())
        for label, written in demo.LABELS.items()
        for match in re.finditer(re.escape(written), text)
    ]
    return Checked(text, found)


def words(*texts: str) -> set[str]:
    return {word for text in texts for word in re.findall(r"\w{3,}", text.casefold())}


class Demo(unittest.TestCase):
    def setUp(self):
        self.texts = [email.whole() for email in demo.EMAILS] + demo.REQUESTS
        self.table = Labels()
        self.seen = self.table.hide([engine(text) for text in self.texts])

    def test_claude_sees_what_the_file_says(self):
        for seen, expected in zip(self.seen, demo.MASKED, strict=True):
            self.assertEqual(seen, expected)

    def test_nothing_personal_is_left(self):
        secrets = words(*demo.LABELS.values())
        self.assertIn("connor", secrets)
        self.assertFalse(secrets & words(*demo.MASKED))

    def test_the_labels_stand_for_the_values_in_the_file(self):
        for label, written in demo.LABELS.items():
            self.assertEqual(self.table.reveal(f"[{label}]"), written)

    def test_the_owner_reads_the_real_emails(self):
        for text, seen in zip(self.texts[: len(demo.EMAILS)], self.seen, strict=False):
            self.assertEqual(self.table.reveal(seen), text)


if __name__ == "__main__":
    unittest.main()
