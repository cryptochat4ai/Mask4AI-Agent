"""A visit to the demo page: a conversation with the agent, without its chat and its inbox.

The visitor plays the owner. The agent is the one that answers in the chat, and the emails are those of `emails.toml`,
as if they had just arrived. The masking engine and Claude are the real ones, as long as they work and the money for the
day lasts. Otherwise the ready-made requests get the answer that Claude gave when it was recorded.
"""

import time
from collections import deque
from collections.abc import Callable
from datetime import UTC, datetime, tzinfo
from pathlib import Path
from secrets import token_urlsafe
from threading import Lock

from agent import private_file
from agent.assistant import Assistant
from agent.cc4.account import SessionOnly
from agent.cc4.chat import Message
from agent.cc4.server import Server, Unreachable
from agent.claude import Claude, Letter
from agent.mask.labels import Labels, Masked

from . import EMAILS, RECORDED, TRAPS, Inbox, by_heart

_IDLE = 30 * 60  # seconds without a request, and a conversation can be forgotten
_AT_MOST = 200  # conversations
_A_MINUTE = 20  # texts for the masking engine, which reads 30 for this account: the others are for the agent's owner

_SPENT = "Claude has answered enough questions on this page for today."
_SILENT = "Claude cannot be asked now."

Tell = Callable[[dict], None]  # it takes to the page what happens, one step at a time
Pieces = list[tuple[str, str]]


class Engine:
    """The masking engine, for all the visitors. It reads each text of the demo only once: after that, a visit costs it
    one call for each request that is not ready-made."""

    def __init__(self, account_file: Path):
        self._account_file = account_file
        self._of_the_demo = {email.whole() for email in EMAILS} | set(RECORDED)
        self._known: dict[str, object] = {}
        self._known_lock = Lock()  # two visitors may come together, when nothing is known yet
        self._last_minute: deque[float] = deque()  # when each text went to the engine
        self._last_minute_lock = Lock()

    def post(self, path: str, body: dict) -> object:
        text = body["text"]
        if text not in self._of_the_demo:
            return self._ask(path, body)
        with self._known_lock:
            if text not in self._known:
                self._known[text] = self._ask(path, body)
            return self._known[text]

    def _ask(self, path: str, body: dict) -> object:
        if not self._account_file.exists():
            raise Unreachable("there is no agent on this machine")
        with self._last_minute_lock:
            now = time.monotonic()
            while self._last_minute and now - self._last_minute[0] > 60:
                self._last_minute.popleft()
            if len(self._last_minute) >= _A_MINUTE:
                raise Unreachable("the visitors have sent enough texts in the last minute")
            self._last_minute.append(now)
        with Server(SessionOnly(self._account_file)) as server:
            return server.post(path, body)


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
    """Claude, while the page looks on: what goes to it, what it says and what it costs."""

    def __init__(self, budget: Budget, sent: Callable[[list[Letter], Masked], None]):
        super().__init__()
        self.said: str | None = None
        self._budget = budget
        self._sent = sent

    def ask(self, letters: list[Letter], request: Masked, language: str, now: datetime) -> str:
        self._sent(letters, request)
        until_now = self.cost
        try:
            self.said = super().ask(letters, request, language, now)
        finally:
            self._budget.spend(self.cost - until_now)
        return self.said


class _Memory:
    """The agent asks Claude at once. A visitor can write «review on», but only for the visit: nothing is saved."""

    review = False

    def save(self) -> None:
        pass


class Conversation:
    """One visitor and the agent."""

    def __init__(self, engine: Engine, budget: Budget, zone: tzinfo):
        self.used = 0.0  # when, the last time
        self._budget = budget
        self._claude = _Claude(budget, self._sent)
        self._agent = Assistant(engine, _Memory(), Inbox(), self._claude, lambda wait: None, zone)
        self._lock = Lock()  # one request at a time
        self._request = ""
        self._tell: Tell = lambda step: None

    def ask(self, request: str, tell: Tell) -> None:
        """Answer the visitor. The page is told first what goes to Claude, and then what comes back."""
        with self._lock:
            why = _SPENT
            if self._budget.lasts():
                self._request, self._tell, self._claude.said = request, tell, None
                text = self._agent.answer(Message(0, request, forwarded=False))
                if self._claude.said is not None:
                    answer = self._agent.labels.pieces(self._claude.said)
                    footer = text.removeprefix("".join(real for _, real in answer)).strip()
                    return tell({"answer": _both_sides(answer), "note": footer})
                if not self._agent.trouble or request not in RECORDED:
                    return tell({"note": text})  # it did not need Claude, or could not ask it
                why = _SILENT
            if request not in RECORDED:
                return tell({"note": f"{why} The ready-made questions still work, with recorded answers."})
            labels, emails, masked = record(request)
            tell(_sent(labels, [Letter("", email) for email in emails], masked, request))
            tell({"answer": _both_sides(labels.pieces(RECORDED[request])), "recorded": why})

    def _sent(self, letters: list[Letter], request: Masked) -> None:
        self._tell(_sent(self._agent.labels, letters, request, self._request))


class Visits:
    """The conversations of all the visitors. They are only in memory."""

    def __init__(self, engine: Engine, budget: Budget):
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
    """The emails and a ready-made request as Claude saw them when its answer was recorded."""
    labels = Labels()
    *emails, masked = labels.hide([by_heart(text) for text in [*(email.whole() for email in EMAILS), request]])
    return labels, emails, masked


def _sent(labels: Labels, letters: list[Letter], request: Masked, written: str) -> dict:
    emails = [{"title": letter.title, **parts(labels, letter.text)} for letter in letters]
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


def parts(labels: Labels, email: Masked) -> dict:
    """An email for the page. If it is a trap, the page says so: Claude does not know."""
    head, _, text = email.partition("\n\n")
    sender, _, subject = head.partition("\n")
    names = {"sender": sender.removeprefix("From: "), "subject": subject.removeprefix("Subject: "), "text": text}
    sides = {name: _both_sides(labels.pieces(part)) for name, part in names.items()}
    return {**sides, "trap": TRAPS.get(names["subject"])}


def _both_sides(pieces: Pieces) -> list[str | list[str]]:
    """For the page: a text is a piece that is the same on both sides, a couple is a label and what it stands for."""
    return [seen if seen == real else [seen, real] for seen, real in pieces]
