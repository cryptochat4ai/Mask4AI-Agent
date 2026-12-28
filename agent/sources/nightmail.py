"""The emails that reach a Nightmail inbox, and the replies that leave from it, through a Fly.io connector."""

from datetime import datetime

from ..gateway import Rejected, Unavailable, connector, get, post
from .email import Email

# With these two answers, nobody knows whether a reply has left
_PERHAPS_SENT = ("IDEMPOTENCY_IN_PROGRESS", "IDEMPOTENCY_OUTCOME_UNKNOWN")


class Nightmail:
    """The key in the connector opens one inbox and no other, so there is nothing to choose here. It can read, and reply
    to who has written: it cannot write to anybody else."""

    def __init__(self):
        self._address = self._inbox = ""
        self._cursor = "0"  # up to here, the inbox has been read
        self._emails: list[Email] = []

    def since(self, moment: datetime) -> list[Email]:
        """What arrived from that moment on, oldest first. Junk is not included, nor emails whose sender is not who they
        say: Nightmail keeps them apart."""
        if not self._inbox:
            self._address = f"{connector('nightmail.dev')}/v1"
            [inbox, *_] = get(f"{self._address}/inboxes")["data"]
            self._inbox = inbox["id"]
        messages = f"{self._address}/inboxes/{self._inbox}/messages"
        more = True
        while more:
            page = get(f"{messages}?limit=100&after={self._cursor}")
            new = [row for row in page["data"] if datetime.fromisoformat(row["receivedAt"]) >= moment]
            self._emails += [_email(get(f"{messages}/{row['id']}")) for row in new]
            self._cursor, more = page["cursor"], page["hasMore"]
        return [email for email in self._emails if email.received >= moment]

    def reply(self, email: Email, text: str, once: str) -> None:
        """Reply to an email, at the address that it came from. If Nightmail would write to another one, for example
        because the email asks for it with a «Reply-To», it must refuse. With the same `once`, a reply leaves once."""
        body = {
            "text": text,
            "quote": False,
            "addressId": self._inbox,
            "replyToMessageId": email.id,
            "expectedRecipients": {"to": [email.address], "cc": [], "bcc": []},
        }
        try:
            post(f"{self._address}/inbound/threads/{email.thread}/reply", body, once)
        except Rejected as reason:
            if reason.why in _PERHAPS_SENT:
                raise Unavailable(str(reason)) from reason
            raise


def _email(message: dict) -> Email:
    sender = message["from"]
    return Email(
        sender=sender["name"] or sender["address"],
        subject=message["subject"] or "",
        text=(message["text"] or "").strip(),
        received=datetime.fromisoformat(message["receivedAt"]),
        address=sender["address"],
        id=message["id"],
        thread=message["threadId"],
    )
