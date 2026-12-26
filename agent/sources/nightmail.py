"""The emails that reach a Nightmail inbox, read through a Fly.io connector."""

from datetime import datetime

from ..gateway import connector, get
from .email import Email


class Nightmail:
    """The key in the connector opens one inbox and no other, so there is nothing to choose here."""

    def __init__(self):
        self._messages: str | None = None  # their address
        self._cursor = "0"  # up to here, the inbox has been read
        self._emails: list[Email] = []

    def since(self, moment: datetime) -> list[Email]:
        """What arrived from that moment on, oldest first. Junk is not included, nor emails whose sender is not who they
        say: Nightmail keeps them apart."""
        if self._messages is None:
            address = connector("nightmail.dev")
            [inbox, *_] = get(f"{address}/v1/inboxes")["data"]
            self._messages = f"{address}/v1/inboxes/{inbox['id']}/messages"
        more = True
        while more:
            page = get(f"{self._messages}?limit=100&after={self._cursor}")
            new = [row for row in page["data"] if datetime.fromisoformat(row["receivedAt"]) >= moment]
            self._emails += [_email(get(f"{self._messages}/{row['id']}")) for row in new]
            self._cursor, more = page["cursor"], page["hasMore"]
        return [email for email in self._emails if email.received >= moment]


def _email(message: dict) -> Email:
    sender = message["from"]
    return Email(
        sender=sender["name"] or sender["address"],
        subject=message["subject"] or "",
        text=(message["text"] or "").strip(),
        received=datetime.fromisoformat(message["receivedAt"]),
    )
