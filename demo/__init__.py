"""The demo: seven made-up emails, three in English and four in Italian, and what their owner asks about them."""

import re
import tomllib
from dataclasses import replace
from datetime import datetime
from operator import itemgetter
from pathlib import Path

from agent.mask.finder import KINDS
from agent.sources.email import Email

_STORED = tomllib.loads(Path(__file__).with_name("emails.toml").read_text(encoding="utf-8"))
_NOW = datetime.now().astimezone()

EMAILS = [
    Email(item["from"], item["subject"], item["text"].strip(), _NOW, item["address"]) for item in _STORED["email"]
]
REQUESTS = [request["text"] for request in _STORED["request"]]

# What the page has about each email on the side of the owner only, by its subject: Claude does not get it
ASIDE = {item["subject"]: {"address": item["address"], "trap": item.get("trap")} for item in _STORED["email"]}

# The same texts as Claude must see them, first the emails and then the requests, and what is behind each label
MASKED = [item["masked"].strip() for item in _STORED["email"] + _STORED["request"]]
LABELS: dict[str, str] = _STORED["labels"]

# The ready-made questions of the page, and what Claude answered to them once, word for word: the page shows it when it
# cannot ask Claude. The answers are by the question as Claude gets it
_RECORDED = [item for item in _STORED["request"] if "answer" in item]
READY = [item["text"] for item in _RECORDED]
ANSWERS = {item["masked"]: item["answer"].strip() for item in _RECORDED}


class Inbox:
    """The emails, as if they had just arrived. A reply goes nowhere: this inbox only counts it."""

    def __init__(self):
        now = datetime.now().astimezone()
        self._emails = [replace(email, received=now) for email in EMAILS]
        self.replies = 0

    def since(self, moment: datetime) -> list[Email]:
        return self._emails

    def reply(self, email: Email, text: str, once: str) -> None:
        self.replies += 1


class ByHeart:
    """It answers in place of the masking engine, but only for the demo: the file knows what there is to hide."""

    _kinds = {label: kind for kind, label in KINDS.items()}

    def post(self, path: str, body: dict) -> dict:
        found = [
            {"start": match.start(), "end": match.end(), "kind": self._kinds[name], "norm": written.lower()}
            for name, written in ((label.rpartition("_")[0], written) for label, written in LABELS.items())
            for match in re.finditer(re.escape(written), body["text"])
        ]
        return {"other_language": False, "found": sorted(found, key=itemgetter("start"))}
