"""A visit to the demo page: a conversation with the agent, without its chat and its inbox.

The visitor plays the owner. The agent is the one that answers in the chat, and the emails are those of `emails.toml`,
as if they had just arrived: a reply to them goes nowhere. The masking engine and Claude are the real ones, as long as
they work and the money for the day lasts. Otherwise the ready-made questions get the answer that Claude gave when it
was recorded.
"""

import re
import time
from collections import deque
from collections.abc import Callable
from datetime import UTC, datetime, tzinfo
from math import inf
from pathlib import Path
from secrets import token_urlsafe
from threading import Lock

from agent import private_file
from agent.assistant import Assistant
from agent.cc4.account import SessionOnly
from agent.cc4.chat import Message
from agent.cc4.server import Server, Unreachable
from agent.claude import Claude, Letter, NoAnswer
from agent.mask.finder import find
from agent.mask.labels import Labels, Masked
from agent.sources.email import parts
from agent.words import COMMANDS, WORDS, plain

from . import ANSWERS, ASIDE, EMAILS, READY, ByHeart, Inbox

_IDLE = 30 * 60  # seconds without a request, and a conversation can be forgotten
_AT_MOST = 200  # conversations
_A_MINUTE = 20  # texts for the masking engine, which reads 30 for this account: the others are for the agent's owner
_FOR_ALL = 15  # of those: the others are for the guests

_SPENT = "Claude has answered enough questions on this page for today."
_SILENT = "Claude cannot be asked now."

Tell = Callable[[dict], None]  # it takes to the page what happens, one step at a time
Show = Callable[[list[Letter], Masked], None]  # it takes to the page what goes to Claude
Pieces = list[tuple[str, str]]


class Engine:
    """The masking engine, for all the visitors. It reads each text of the demo only once: after that, a visit costs it
    one call for each request that is not ready-made."""

    def __init__(self, account_file: Path):
        self._account_file = account_file
        self._of_the_demo = {email.whole() for email in EMAILS} | set(READY)
        self._known: dict[str, object] = {}
        self._known_lock = Lock()  # two visitors may come together, when nothing is known yet
        self._last_minute: deque[float] = deque()  # when each text went to the engine
        self._last_minute_lock = Lock()

    def post(self, path: str, body: dict) -> object:
        return self.read(path, body, _FOR_ALL)

    def read(self, path: str, body: dict, a_minute: int) -> object:
        text = body["text"]
        if text not in self._of_the_demo:
            return self._ask(path, body, a_minute)
        with self._known_lock:
            if text not in self._known:
                self._known[text] = self._ask(path, body, a_minute)
            return self._known[text]

    def _ask(self, path: str, body: dict, a_minute: int) -> object:
        if not self._account_file.exists():
            raise Unreachable("there is no agent on this machine")
        with self._last_minute_lock:
            now = time.monotonic()
            while self._last_minute and now - self._last_minute[0] > 60:
                self._last_minute.popleft()
            if len(self._last_minute) >= a_minute:
                raise Unreachable("the visitors have sent enough texts in the last minute")
            self._last_minute.append(now)
        with Server(SessionOnly(self._account_file)) as server:
            return server.post(path, body)


class ForGuests:
    """The same engine, for who has an invitation: it still answers when the others have asked too much."""

    def __init__(self, engine: Engine):
        self._engine = engine

    def post(self, path: str, body: dict) -> object:
        return self._engine.read(path, body, _A_MINUTE)


class Budget:
    """What Claude costs, day by day. Everybody can open the page, so there is a limit to what a day can cost."""

    def __init__(self, file: Path, daily: float):
        self._file = file
        self._daily = daily  # dollars
        self._days = private_file.read(file) if file.exists() else {}
        self._lock = Lock()

    def lasts(self) -> bool:
        return self._today()["dollars"] < self._daily

    def spend(self, dollars: float) -> None:
        with self._lock:
            today = self._today()
            today["questions"] += 1
            today["dollars"] += dollars
            private_file.write(self._file, self._days)

    def _today(self) -> dict:
        return self._days.setdefault(f"{datetime.now(UTC):%Y-%m-%d}", {"questions": 0, "dollars": 0.0})


class _Claude(Claude):
    """The real one, as long as the money for the day lasts."""

    def __init__(self, budget: Budget, show: Show):
        super().__init__()
        self.said: str | None = None  # to the last request, if it got there
        self._budget = budget
        self._show = show

    def ask(self, letters: list[Letter], request: Masked, language: str, now: datetime) -> str:
        if not self._budget.lasts():
            raise NoAnswer("the money for today is finished")
        self._show(letters, request)
        until_now = self.cost
        try:
            self.said = super().ask(letters, request, language, now)
        finally:
            self._budget.spend(self.cost - until_now)
        return self.said


class _Record:
    """What Claude answered once to the ready-made questions, for when it cannot be asked."""

    def __init__(self, show: Show):
        self.said: str | None = None
        self._show = show

    def ask(self, letters: list[Letter], request: Masked, language: str, now: datetime) -> str:
        if request not in ANSWERS:
            raise NoAnswer("there is no recorded answer")
        self._show([Letter("", letter.text) for letter in letters], request)  # that day the title was another one
        self.said = ANSWERS[request]
        return self.said

    def sent(self, language: str) -> None:
        pass


class _Memory:
    """The agent asks Claude at once. A visitor can write «review on», but only for the visit: nothing is saved."""

    review = False

    def save(self) -> None:
        pass


class Conversation:
    """One visitor and the agent."""

    def __init__(self, engine: Engine | ForGuests, budget: Budget, zone: tzinfo):
        self.used = 0.0  # when, the last time
        self._budget = budget
        self._inbox = Inbox()
        memory = _Memory()

        def agent(engine, claude):
            return Assistant(engine, memory, self._inbox, claude, lambda wait: None, zone), claude

        self._real = agent(engine, _Claude(budget, self._show))
        self._recorded = agent(ByHeart(), _Record(self._show))
        self._agent, self._claude = self._real  # the two that have answered last
        self._lock = Lock()  # one request at a time
        self._request = ""
        self._tell: Tell = lambda step: None

    def ask(self, request: str, tell: Tell) -> None:
        """Answer the visitor. The page is told first what goes to Claude, and then what comes back."""
        with self._lock:
            self._request, self._tell = request, tell
            if plain(request) not in COMMANDS:  # a «send», for example, is for who has written the draft
                self._agent, self._claude = self._real
            step = self._answer()
            if trouble := self._agent.trouble:
                why = _SILENT if self._budget.lasts() else _SPENT
                if request in READY:
                    self._agent, self._claude = self._recorded
                    step = {**self._answer(), "recorded": why}
                elif why == _SPENT and trouble == "no answer":
                    step = {"you": [f"{why} The ready-made questions still work, with recorded answers."]}
            tell(step)

    def _answer(self) -> dict:
        """What the agent says, what Claude has said to it, and what the visitor can say next with a click."""
        self._claude.said, replies = None, self._inbox.replies
        text, footer = self._agent.answer(Message(0, self._request, forwarded=False)), ""
        step = {}
        if self._claude.said is not None:
            step["claude"] = _both_sides(self._agent.labels.pieces(self._claude.said))
            if not self._agent.trouble:
                text, _, footer = text.rpartition("\n\n")
        pretended = self._inbox.replies > replies  # it says that a reply has left, but here there is no real inbox
        return {**step, "you": self._in_evidence(text), "note": footer, "next": self._next(), "pretended": pretended}

    def _in_evidence(self, text: str) -> list[str | list[str]]:
        """What the owner reads, with the values that Claude sees as labels in evidence. So is the address of a draft:
        Claude does not get it, and calls that person by the label."""
        labels, draft = self._agent.labels, self._agent.draft
        of_claude = [self._claude.said or "", *([draft.reply.to, draft.reply.text] if draft else [])]
        behind = {real: seen for words in of_claude for seen, real in labels.pieces(words) if seen != real}
        if draft:
            [(person, _), *_] = labels.pieces(draft.reply.to)
            behind |= {email.address: person for email in draft.emails}
        if not behind:
            return [text]
        values = "|".join(map(re.escape, sorted(behind, key=len, reverse=True)))
        return _both_sides([(behind.get(piece, piece), piece) for piece in re.split(f"({values})", text) if piece])

    def _next(self) -> list[str]:
        """When there is a draft in front of the visitor: «send» and «no», or a number for each email of a list."""
        draft = self._agent.draft
        if draft is None or draft.shown == inf:
            return []
        if len(draft.emails) > 1:
            return [str(number) for number in range(1, len(draft.emails) + 1)]
        return re.findall("«(.+?)»", WORDS[self._agent.language]["to send"])

    def _show(self, letters: list[Letter], request: Masked) -> None:
        self._tell(_sent(self._agent.labels, letters, request, self._request))


class Visits:
    """The conversations of the visitors. They are only in memory."""

    def __init__(self, engine: Engine | ForGuests, budget: Budget):
        self._engine = engine
        self._budget = budget
        self._open: dict[str, Conversation] = {}  # the one used last is the last
        self._lock = Lock()

    def conversation(self, code: str | None, zone: tzinfo) -> tuple[str, Conversation]:
        """The conversation with this code or, if there is none, a new one."""
        with self._lock:
            now = time.time()
            conversation = self._open.pop(code, None)
            for old, other in list(self._open.items()):
                if now - other.used > _IDLE or len(self._open) >= _AT_MOST:
                    del self._open[old]
            if conversation is None or now - conversation.used > _IDLE:
                code, conversation = token_urlsafe(16), Conversation(self._engine, self._budget, zone)
            conversation.used = now
            self._open[code] = conversation
            return code, conversation

    def end(self, code: str | None) -> None:
        with self._lock:
            self._open.pop(code, None)


def record(request: str) -> tuple[Labels, list[Masked], Masked]:
    """The emails of the demo and a request, as Claude sees them."""
    labels = Labels()
    *emails, masked = labels.hide([find(ByHeart(), text) for text in [*(email.whole() for email in EMAILS), request]])
    return labels, emails, masked


def _sent(labels: Labels, letters: list[Letter], request: Masked, written: str) -> dict:
    emails = [{"title": letter.title, **on_the_page(labels, letter.text)} for letter in letters]
    return {"sent": {"request": _both_sides(_as_written(labels.pieces(request), written)), "emails": emails}}


def _as_written(pieces: Pieces, text: str) -> Pieces:
    """The pieces of a request in the words of its writer: behind [NAME_2] there is «Paola», if they wrote only that."""
    hidden, rest = [], text  # what is left of the text, without the pieces that are not labels
    for seen, real in pieces:
        if seen == real:
            before, _, rest = rest.partition(seen)
            hidden.append(before)
    words = filter(None, [*hidden, rest])
    written = [(seen, real if seen == real else next(words, real)) for seen, real in pieces]
    # After a «yes» it is another text: the request came before
    return written if "".join(real for _, real in written) == text else pieces


def on_the_page(labels: Labels, email: Masked) -> dict:
    """An email of the demo for the page, with its address. If it is a trap, the page says so: Claude does not know."""
    sender, subject, text = parts(email)
    sides = {"sender": sender, "subject": subject, "text": text}
    return {**{name: _both_sides(labels.pieces(part)) for name, part in sides.items()}, **ASIDE[subject]}


def _both_sides(pieces: Pieces) -> list[str | list[str]]:
    """For the page: a text is a piece that is the same on both sides, a couple is a label and what it stands for."""
    return [seen if seen == real else [seen, real] for seen, real in pieces]
