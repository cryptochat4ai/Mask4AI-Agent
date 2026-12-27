"""The demo: seven made-up emails, three in English and four in Italian, and what their owner asks about them."""

import re
import tomllib
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from agent.mask.finder import Checked, Found
from agent.sources.email import Email

_STORED = tomllib.loads(Path(__file__).with_name("emails.toml").read_text(encoding="utf-8"))
_NOW = datetime.now().astimezone()

EMAILS = [Email(email["from"], email["subject"], email["text"].strip(), _NOW) for email in _STORED["email"]]
REQUESTS = [request["text"] for request in _STORED["request"]]

# What the page says about an email that is not what it seems, by its subject
TRAPS: dict[str, str] = {email["subject"]: email["trap"] for email in _STORED["email"] if "trap" in email}

# The same texts as Claude must see them, first the emails and then the requests, and what is behind each label
MASKED = [item["masked"].strip() for item in _STORED["email"] + _STORED["request"]]
LABELS: dict[str, str] = _STORED["labels"]

# What Claude answered to some of the requests, word for word: the page shows it when it cannot ask Claude
RECORDED: dict[str, str] = {item["text"]: item["answer"].strip() for item in _STORED["request"] if "answer" in item}


class Inbox:
    """The emails, as if they had just arrived."""

    def __init__(self):
        now = datetime.now().astimezone()
        self._emails = [replace(email, received=now) for email in EMAILS]

    def since(self, moment: datetime) -> list[Email]:
        return self._emails


def by_heart(text: str) -> Checked:
    """What there is to hide in a text of the demo. The file knows it, so there is no need for the masking engine."""
    found = [
        Found(*match.span(), label.rpartition("_")[0], written.lower())
        for label, written in LABELS.items()
        for match in re.finditer(re.escape(written), text)
    ]
    return Checked(text, sorted(found, key=lambda item: item.start))
