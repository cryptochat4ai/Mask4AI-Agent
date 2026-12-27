"""The demo: seven made-up emails, three in English and four in Italian, and what their owner asks about them."""

import tomllib
from datetime import datetime
from pathlib import Path

from agent.sources.email import Email

_STORED = tomllib.loads(Path(__file__).with_name("emails.toml").read_text(encoding="utf-8"))
_NOW = datetime.now().astimezone()

EMAILS = [Email(email["from"], email["subject"], email["text"].strip(), _NOW) for email in _STORED["email"]]
REQUESTS = [request["text"] for request in _STORED["request"]]

# The same texts as Claude must see them, first the emails and then the requests, and what is behind each label
MASKED = [item["masked"].strip() for item in _STORED["email"] + _STORED["request"]]
LABELS: dict[str, str] = _STORED["labels"]
