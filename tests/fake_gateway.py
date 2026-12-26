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

    def arrive(self, sender: str, subject: str | None, text: str | None, received: datetime | None = None) -> None:
        self.emails.append(
            {
                "id": f"message-{len(self.emails) + 1}",
                "from": {"name": sender, "address": "somebody@example.com"},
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
            case "POST", "api.anthropic.com", "v1", "messages":
                self.asked.append(body)
                if isinstance(self.claude_says, int):
                    return self.claude_says, {"type": "error", "error": {"type": "error", "message": "no"}}, {}
                return 200, self._message(), {}
        raise AssertionError(f"the agent should never call {method} {path}")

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
