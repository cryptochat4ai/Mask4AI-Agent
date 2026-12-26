"""An email, wherever it comes from."""

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class Email:
    sender: str  # the name: Claude does not need the address
    subject: str
    text: str
    received: datetime

    def whole(self) -> str:
        """All that Claude has to know, as one text: this is what gets masked."""
        return f"From: {_one_line(self.sender)}\nSubject: {_one_line(self.subject)}\n\n{self.text}"


def _one_line(field: str) -> str:
    """A name with a line break inside could pretend to be the text of the email."""
    return " ".join(field.split())
