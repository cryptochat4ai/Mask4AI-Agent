"""An email, wherever it comes from."""

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class Email:
    sender: str  # the name
    subject: str
    text: str
    received: datetime
    address: str = ""  # of the sender. Claude does not get it: it does not need it
    id: str = ""  # these two are for the inbox, when it is time to reply
    thread: str = ""

    def whole(self) -> str:
        """All that Claude has to know, as one text: this is what gets masked."""
        return f"From: {one_line(self.sender)}\nSubject: {one_line(self.subject)}\n\n{self.text}"


def parts(whole: str) -> tuple[str, str, str]:
    """The sender, the subject and the text of a whole email. It may be a masked one."""
    head, _, text = whole.partition("\n\n")
    sender, _, subject = head.partition("\n")
    return sender.removeprefix("From: "), subject.removeprefix("Subject: "), text


def one_line(field: str) -> str:
    """A name with a line break inside could pretend to be the text of the email."""
    return " ".join(field.split())
