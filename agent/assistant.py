"""What the agent does with a message from its owner."""

import logging
import time
import traceback
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, tzinfo
from math import inf

from .cc4.chat import Message
from .cc4.memory import Memory
from .cc4.server import Refused, Server, Unreachable
from .claude import Claude, Declined, Letter, NoAnswer
from .gateway import Rejected, Unavailable
from .mask.finder import Checked, NoEngine, NotMasked, find
from .mask.labels import Labels, Masked, tidy
from .replies import Draft, Reply, about, cut
from .sources.email import Email, one_line, parts
from .sources.nightmail import Nightmail
from .words import COMMANDS, LINE, WORDS, language_of, plain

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
        self.language = "en"  # the one that the owner used last
        self.draft: Draft | None = None  # it waits for a «send»
        self.trouble: str | None = None  # what went wrong with the last message
        self._server = server
        self._memory = memory
        self._inbox = inbox
        self._claude = claude
        self._write = write  # in the chat, while the answer is not ready
        self._zone = zone  # of the owner: without one, that of this machine
        self._checked: dict[str, Checked | None] = {}  # each email goes to the masking engine once
        self._emails: list[Email] = []  # the recent ones, at the last request
        self._masked: dict[str, Masked] = {}  # each email, as Claude sees it
        self._done: set[str] = set()  # the emails that Claude has had, or cannot have
        self._waiting: _Exchange | None = None  # for a «yes»
        self._last: _Exchange | None = None
        self._asked = ""  # all the requests that Claude has had
        self._chosen: dict[tuple[str, str], list[Email]] = {}  # by the owner, for a sender and a subject
        self._answered: Email | None = None  # the last one that got a reply

    def answer(self, message: Message) -> str:
        self.trouble = None
        try:
            return self._answer(message)
        except tuple(_TROUBLES) as trouble:
            log.warning("no answer: %s: %s", type(trouble).__name__, trouble)
            self.trouble = next(words for kind, words in _TROUBLES.items() if isinstance(trouble, kind))
        except Exception as problem:  # never leave the owner without an answer. Only the places go in the log
            places = "".join(traceback.format_tb(problem.__traceback__))
            log.error("unexpected %s:\n%s", type(problem).__name__, places)
            self.trouble = "trouble"
        return self._say(self.trouble)

    def _answer(self, message: Message) -> str:
        if message.forwarded:
            return self._say("forwarded")
        said = plain(message.text)
        action, language = COMMANDS.get(said, ("ask", None))
        self.language = language or self.language
        if action == "ping":
            return "pong"
        if action == "show":
            return self._show()
        if action == "send" and "?" not in message.text:
            return self._send(message.written)
        if action in ("yes", "no"):
            return self._confirm(message.text, action == "yes")
        if action in ("review on", "review off"):
            self._memory.review = action == "review on"
            self._memory.save()
            return self._say(action)
        if action == "help" or not said:
            return self._say("help", days=RECENT.days, most=AT_MOST)
        if self.draft and self.draft.choose(said):
            self._chosen[about(self.draft.reply.to, self.draft.reply.subject)] = self.draft.emails
            return self._show_draft()
        return self._request(message.text)

    def _request(self, text: str) -> str:
        self._waiting = None
        if self.draft:
            self.draft.shown = inf  # the owner has something else in mind now: a «send» will show it again
        self.language = language_of(text) or self.language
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
        now = self._now()
        # An email sent twice counts once: the last copy. From another address it is another email
        copies = {(email.whole(), email.address): email for email in self._inbox.since(now - RECENT)}
        self._emails = sorted(copies.values(), key=lambda email: email.received)[-AT_MOST:]
        new = [email for email in self._emails if email.whole() not in self._done]
        if new and not self._memory.review:
            self._ask_to_wait()
        readable, left_out = [], []
        for email in new:
            (readable if self._check(email) else left_out).append(email)
        *texts, masked = self.labels.hide([*(self._checked[email.whole()] for email in readable), request])
        self._masked |= {email.whole(): text for email, text in zip(readable, texts, strict=True)}
        # Without a number in the title: Claude would call an email by that number, which the owner does not see
        letters = [
            Letter(f"Received {_when(email.received.astimezone(self._zone), now)}", text)
            for email, text in zip(readable, texts, strict=True)
        ]
        return _Exchange(self.language, readable, left_out, letters, masked)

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
        self._asked += tidy(exchange.request) + "\n"
        words, reply = cut(exchange.answer)
        draft = self._keep(reply) if reply else ""
        left_out = [self._say("left out", **_facts(email)) for email in exchange.left_out]
        footer = self._say("footer", hidden=len(self.labels))
        return "\n\n".join(filter(None, [self.labels.reveal(words), draft, *left_out, footer]))

    # ---------- a reply to an email ----------

    def _keep(self, reply: Reply) -> str:
        """A draft waits for the owner. Claude only says whose email it is for, by a label: the address is the one that
        the email came from. With the same name on two addresses, one may be of somebody else, so the owner chooses."""
        if unknown := self.labels.unknown(reply.text):
            return self._say("unknown label", label=unknown[0])
        to, subject = about(reply.to, reply.subject)
        heads = {email: self._head(email) for email in self._emails if email.whole() in self._masked}
        theirs = [email for email, head in heads.items() if head[0] == to]
        if not theirs:
            return self._say("nobody", days=RECENT.days)
        if len({email.address for email in theirs}) == 1:
            theirs = ([email for email in theirs if heads[email][1] == subject] or theirs)[-1:]
        self.draft = Draft(reply.unsigned(self._asked), self._chosen.get((to, subject), theirs))
        return self._show_draft()

    def _head(self, email: Email) -> tuple[str, str]:
        """Sender and subject of an email, as Claude sees them."""
        sender, subject, _ = parts(self._masked[email.whole()])
        return about(sender, subject)

    def _show_draft(self) -> str:
        """Just what would leave, and where it would go."""
        # The first time counts: if the clock of the owner is slow, their next «send» must not look older again
        self.draft.shown = min(self.draft.shown, time.time())
        if len(self.draft.emails) > 1:
            choices = [self._say("one of them", number=n, **_facts(e)) for n, e in enumerate(self.draft.emails, 1)]
            return self._say("which one", emails="\n".join(choices))
        [email], reply = self.draft.emails, self.draft.reply
        warnings = []
        if tidy(reply.to) not in self._asked:
            warnings.append(self._say("not named", **_facts(email)))
        known = self._asked + tidy(self._masked[email.whole()])
        others = [real for seen, real in self.labels.pieces(reply.text) if seen != real and tidy(seen) not in known]
        if others:
            warnings.append(self._say("from other emails", data=", ".join(dict.fromkeys(others))))
        what_now = "\n".join([*warnings, self._words["to send"]])
        return self._say("draft", text=self.labels.reveal(reply.text), what_now=what_now, line=LINE, **_facts(email))

    def _send(self, written: float) -> str:
        if self.draft is None:
            return self._say("already sent", **_facts(self._answered)) if self._answered else self._say("no draft")
        if written < self.draft.shown or len(self.draft.emails) > 1:
            return self._show_draft()
        [email] = self.draft.emails
        try:
            self._inbox.reply(email, self.labels.reveal(self.draft.reply.text), self.draft.once)
        except Rejected as reason:
            log.warning("a reply did not leave: %s", reason)
            if reason.why == "CONTENT_REJECTED_SPAM":
                return self._say("taken for spam")
            return self._say("not sent", why=self._words.get(reason.why, reason.why))
        except Unavailable as reason:
            log.warning("nobody knows if a reply has left: %s", reason)
            return self._say("perhaps sent")
        log.info("a reply has left")
        self._claude.sent(self.language)
        self.draft, self._answered = None, email
        return self._say("sent", **_facts(email))

    # ---------- the other words of the owner ----------

    def _confirm(self, text: str, yes: bool) -> str:
        exchange, self._waiting = self._waiting, None
        if exchange:
            if not yes:
                return self._say("stopped")
            self.language = exchange.language
            if exchange.letters:
                self._ask_to_wait()
            return self._ask(exchange)
        if self.draft and self.draft.shown < inf:
            if yes:
                return self._say("say send")
            self.draft = None
            return self._say("dropped")
        if self._last and not self._memory.review:
            return self._request(text)  # it is for Claude, which may have asked something
        return self._say("nothing to confirm")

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
        return WORDS[self.language]

    def _say(self, what: str, **details: object) -> str:
        return self._words[what].format(**details)


def _facts(email: Email) -> dict[str, str]:
    facts = {"address": email.address, "sender": email.sender, "subject": email.subject}
    return {name: one_line(fact) for name, fact in facts.items()}  # a subject must not look like the words of the agent


def _when(moment: datetime, now: datetime) -> str:
    """«today, Saturday 26 December, at 19:54». From the date alone, Claude does not always work out which day it was.
    From «today» alone, it did not find the emails of that day when it was asked about them again."""
    days = (now.date() - moment.date()).days
    date = f"{moment:%A %d %B}"
    day = {0: f"today, {date},", 1: f"yesterday, {date},"}.get(days, f"on {date}")
    return f"{day} at {moment:%H:%M}"
