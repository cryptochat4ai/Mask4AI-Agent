"""What the agent does with a message from its owner."""

import logging
import traceback
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, tzinfo

from .cc4.chat import Message
from .cc4.memory import Memory
from .cc4.server import Refused, Server, Unreachable
from .claude import Claude, Declined, Letter, NoAnswer
from .gateway import Unavailable
from .mask.finder import Checked, NoEngine, NotMasked, find
from .mask.labels import Labels, Masked
from .sources.email import Email
from .sources.nightmail import Nightmail
from .words import COMMANDS, WORDS, language_of

log = logging.getLogger(__name__)

RECENT = timedelta(days=3)  # older emails stay in the inbox
AT_MOST = 20  # emails for one request: the masking engine reads 30 texts a minute

_TROUBLES = {  # what can stop a request -> what the owner is told
    NotMasked: "not masked",
    NoEngine: "no engine",
    Unavailable: "no inbox",
    NoAnswer: "no answer",
    Declined: "declined",
}


@dataclass
class _Exchange:
    """A request to Claude, with the emails that go with it, and then the answer."""

    language: str
    emails: list[Email]  # those that Claude has not had yet
    left_out: list[Email]  # those that could not be masked
    letters: list[Letter]
    request: Masked
    answer: str = ""


class Assistant:
    """One conversation with the owner. What it knows (the emails, the labels, what Claude saw) ends with it."""

    def __init__(
        self,
        server: Server,
        memory: Memory,
        inbox: Nightmail,
        claude: Claude,
        write: Callable[[str], None],
        zone: tzinfo | None = None,
    ):
        self.labels = Labels()
        self.trouble: str | None = None  # what went wrong with the last message
        self._server = server
        self._memory = memory
        self._inbox = inbox
        self._claude = claude
        self._write = write  # in the chat, while the answer is not ready
        self._zone = zone  # of the owner: without one, that of this machine
        self._checked: dict[str, Checked | None] = {}  # each email goes to the masking engine once
        self._done: set[str] = set()  # the emails that Claude has had, or cannot have
        self._waiting: _Exchange | None = None  # for a «yes»
        self._last: _Exchange | None = None
        self._language = "en"

    def answer(self, message: Message) -> str:
        self.trouble = None
        try:
            return self._answer(message)
        except tuple(_TROUBLES) as trouble:
            log.warning("no answer: %s: %s", type(trouble).__name__, trouble)
            self.trouble = _TROUBLES[type(trouble)]
        except Exception as problem:  # never leave the owner without an answer. Only the places go in the log
            places = "".join(traceback.format_tb(problem.__traceback__))
            log.error("unexpected %s:\n%s", type(problem).__name__, places)
            self.trouble = "trouble"
        return self._say(self.trouble)

    def _answer(self, message: Message) -> str:
        if message.forwarded:
            return self._say("forwarded")
        action, language = COMMANDS.get(_plain(message.text), ("ask", None))
        self._language = language or self._language
        if action == "ping":
            return "pong"
        if action == "show":
            return self._show()
        if action in ("yes", "no"):
            return self._confirm(action == "yes")
        if action in ("review on", "review off"):
            self._memory.review = action == "review on"
            self._memory.save()
            return self._say(action)
        if action == "help" or not message.text.strip():
            return self._say("help", days=RECENT.days, most=AT_MOST)
        return self._request(message.text)

    def _request(self, text: str) -> str:
        self._waiting = None
        self._language = language_of(text) or self._language
        exchange = self._prepare(find(self._server, text))
        if not self._memory.review:
            return self._ask(exchange)
        self._waiting = exchange
        doubts = ", ".join(f"«{doubt}»" for doubt in self.labels.doubts())
        return self._say(
            "review",
            emails=len(exchange.letters),
            hidden=len(self.labels),
            doubts=doubts or self._words["no doubts"],
        )

    def _prepare(self, request: Checked) -> _Exchange:
        """Everything that Claude needs to answer, already masked."""
        # An email sent twice counts once: the last copy
        now = self._now()
        copies = {email.whole(): email for email in self._inbox.since(now - RECENT)}
        recent = sorted(copies.values(), key=lambda email: email.received)[-AT_MOST:]
        new = [email for email in recent if email.whole() not in self._done]
        if new and not self._memory.review:
            self._ask_to_wait()
        readable, left_out = [], []
        for email in new:
            (readable if self._check(email) else left_out).append(email)
        *texts, masked = self.labels.hide([*(self._checked[email.whole()] for email in readable), request])
        # Without a number in the title: Claude would call an email by that number, which the owner does not see
        letters = [
            Letter(f"Received {_when(email.received.astimezone(self._zone), now)}", text)
            for email, text in zip(readable, texts, strict=True)
        ]
        return _Exchange(self._language, readable, left_out, letters, masked)

    def _ask_to_wait(self) -> None:
        """New emails take about ten seconds. Meanwhile the owner sees an animated face."""
        try:
            self._write(self._say("wait"))
        except (Refused, Unreachable) as reason:  # what counts is the answer
            log.warning("the owner was not asked to wait: %s", reason)

    def _check(self, email: Email) -> Checked | None:
        whole = email.whole()
        if whole not in self._checked:
            try:
                self._checked[whole] = find(self._server, whole)
            except NotMasked as reason:
                log.warning("an email was left out: %s", reason)
                self._checked[whole] = None
        return self._checked[whole]

    def _ask(self, exchange: _Exchange) -> str:
        self._last = exchange  # before asking: even without an answer, Claude may have seen it
        exchange.answer = self._claude.ask(exchange.letters, exchange.request, exchange.language, self._now())
        self._done |= {email.whole() for email in exchange.emails + exchange.left_out}
        left_out = [self._say("left out", subject=e.subject, sender=e.sender) for e in exchange.left_out]
        footer = self._say("footer", hidden=len(self.labels))
        return "\n\n".join([self.labels.reveal(exchange.answer), *left_out, footer])

    def _confirm(self, yes: bool) -> str:
        exchange, self._waiting = self._waiting, None
        if exchange is None:
            return self._say("nothing to confirm")
        if not yes:
            return self._say("stopped")
        self._language = exchange.language
        if exchange.letters:
            self._ask_to_wait()
        return self._ask(exchange)

    def _show(self) -> str:
        exchange = self._waiting or self._last
        if exchange is None:
            return self._say("nothing to show")
        letters = [f"✉️ {letter.title}\n{letter.text}" for letter in exchange.letters]
        pieces = [
            self._say("would see" if exchange is self._waiting else "saw"),
            *(letters or [self._say("no new emails")]),
            f"💬 {self._words['you']}\n{exchange.request}",
        ]
        if exchange.answer:
            pieces.append(f"✨ Claude\n{exchange.answer}")
        return "\n\n".join(pieces)

    def _now(self) -> datetime:
        return datetime.now(UTC).astimezone(self._zone)

    @property
    def _words(self) -> dict[str, str]:
        return WORDS[self._language]

    def _say(self, what: str, **details: object) -> str:
        return self._words[what].format(**details)


def _when(moment: datetime, now: datetime) -> str:
    """«today, Saturday 26 December, at 19:54». From the date alone, Claude does not always work out which day it was.
    From «today» alone, it did not find the emails of that day when it was asked about them again."""
    days = (now.date() - moment.date()).days
    date = f"{moment:%A %d %B}"
    day = {0: f"today, {date},", 1: f"yesterday, {date},"}.get(days, f"on {date}")
    return f"{day} at {moment:%H:%M}"


def _plain(text: str) -> str:
    """Without capitals, extra spaces, quotes around and final punctuation: «Show!» is show."""
    return " ".join(text.casefold().split()).strip("«»\"'").rstrip(" .!?…")
