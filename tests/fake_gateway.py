"""A small stand-in for the gateway of Fly.io, with a Nightmail inbox and Claude behind it."""

from datetime import UTC, datetime

from .local_site import LocalSite

PAGE = 2  # emails that Nightmail lists at once


class FakeGateway(LocalSite):
    def __init__(self):
        super().__init__()
        self.hosts = ["api.anthropic.com", "nightmail.dev"]  # the services with a connector
        self.emails: list[dict] = []
        self.broken: str | None = None  # the end of a path that does not work
        self.asked: list[dict] = []  # the requests to Claude
        self.claude_says: str | dict | int = "OK"  # its answer, or the fields that are not as usual, or an error
        self.sent: list[dict] = []  # the replies that have left
        self.answers_to: dict[str, str] = {}  # the threads that want the replies at another address
        self.lose_answer = False  # the next reply leaves, but nobody knows
        self._marks: dict[str, dict] = {}  # what each Idempotency-Key was for

    def arrive(
        self,
        sender: str,
        subject: str | None,
        text: str | None,
        received: datetime | None = None,
        address: str = "somebody@example.com",
    ) -> None:
        number = len(self.emails) + 1
        self.emails.append(
            {
                "id": f"message-{number}",
                "threadId": f"thread-{number}",
                "from": {"name": sender, "address": address},
                "subject": subject,
                "text": text,
                "receivedAt": (received or datetime.now(UTC)).isoformat().replace("+00:00", "Z"),
            }
        )

    def answer(self, method, path, query, body, headers):
        if self.broken and path.endswith(self.broken):
            return 500, {}, {}
        match method, *path.split("/")[1:]:
            case "GET", "list":
                return 200, {"connections": [self._connection(host) for host in self.hosts]}, {}
            case "GET", "nightmail.dev", "v1", "inboxes":
                return 200, {"data": [{"id": "inbox-1", "name": "Inbox"}]}, {}
            case "GET", "nightmail.dev", "v1", "inboxes", "inbox-1", "messages":
                done = int(query["after"])
                rows = [{**email, "text": None} for email in self.emails[done : done + PAGE]]
                done += len(rows)
                return 200, {"data": rows, "cursor": str(done), "hasMore": done < len(self.emails)}, {}
            case "GET", "nightmail.dev", "v1", "inboxes", "inbox-1", "messages", identifier:
                return 200, next(email for email in self.emails if email["id"] == identifier), {}
            case "POST", "nightmail.dev", "v1", "inbound", "threads", thread, "reply":
                status, content = self._reply(thread, body, headers["Idempotency-Key"])
                if self.lose_answer:
                    self.lose_answer, status = False, 502
                return status, content, {}
            case "POST", "api.anthropic.com", "v1", "messages":
                self.asked.append(body)
                if isinstance(self.claude_says, int):
                    return self.claude_says, {"type": "error", "error": {"type": "error", "message": "no"}}, {}
                return 200, self._message(), {}
        raise AssertionError(f"the agent should never call {method} {path}")

    def _reply(self, thread: str, body: dict, mark: str) -> tuple[int, dict]:
        """Like the real one: a reply goes to who wrote, if that is who the agent expects, and once for each mark."""
        email = next(email for email in self.emails if email["threadId"] == thread)
        assert (body["addressId"], body["replyToMessageId"]) == ("inbox-1", email["id"])
        if mark in self._marks:
            again = self._marks[mark] == body
            return (202, {"data": {}}) if again else (409, {"error": {"code": "IDEMPOTENCY_CONFLICT"}})
        to = self.answers_to.get(thread, email["from"]["address"])
        if body["expectedRecipients"] != {"to": [to], "cc": [], "bcc": []}:
            return 409, {"error": {"code": "INBOUND_RECIPIENTS_CHANGED", "message": f"It goes to {to}"}}
        self._marks[mark] = body
        self.sent.append({"to": to, "text": body["text"], "quote": body["quote"]})
        return 202, {"data": {}}

    def _connection(self, host: str) -> dict:
        return {"upstream_host": host, "gateway_base_url": f"{self.site}/{host}", "display_name": host}

    def _message(self) -> dict:
        text, changes = (self.claude_says, {}) if isinstance(self.claude_says, str) else ("", self.claude_says)
        return {
            "id": "msg_1",
            "type": "message",
            "role": "assistant",
            "model": "claude",
            "content": [{"type": "thinking", "thinking": "", "signature": "s"}, {"type": "text", "text": text}],
            "stop_reason": "end_turn",
            "stop_sequence": None,
            "usage": {"input_tokens": 1, "output_tokens": 1},
            **changes,
        }
