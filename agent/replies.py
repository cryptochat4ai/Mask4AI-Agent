"""The replies to the emails, as Claude drafts them. They are only text: Claude has no address and no way to send."""

import re
from dataclasses import dataclass, field, replace
from math import inf
from secrets import token_urlsafe

from .mask.labels import tidy
from .sources.email import Email

# What the instructions in claude.py ask for. Two lines are there only for Claude. When it writes who the reply is from,
# it does not speak as if it were somebody else; when it writes the language before the text, it does not forget it
_REPLY = re.compile(
    r"<reply>\s*(?:From:[^\n]*\n)?\s*To:([^\n]*)\n\s*Subject:([^\n]*)\n(?:\s*Language:[^\n]*\n)?(.*?)</reply>",
    re.DOTALL,
)


@dataclass(frozen=True)
class Reply:
    """A reply in the words of Claude, with labels."""

    to: str  # who wrote the email
    subject: str  # of the email
    text: str

    def unsigned(self, asked: str) -> "Reply":
        """Without a name at the end, unless the owner gave it. Claude does not know who the owner is, and now and then
        it signs with the name of somebody else."""
        text, _, last = self.text.rpartition("\n")
        name = tidy(last).strip(" ,.")
        given = name in asked and name != tidy(self.to)
        if not text or given or not re.fullmatch(r"\[name_\d+\]", name):
            return self
        return replace(self, text=_without_comma(text))


@dataclass
class Draft:
    """A reply that waits for the «send» of the owner."""

    reply: Reply
    emails: list[Email]  # it is for one of these: if they are more than one, the owner has to say which
    shown: float = inf  # when the owner got it. Infinity: not yet, or then they have asked for something else
    once: str = field(default_factory=token_urlsafe)  # with this mark it cannot leave twice

    def choose(self, number: str) -> bool:
        """The owner says which email it is for, with its place in the list that they have just read."""
        if self.shown == inf or len(self.emails) == 1 or number not in map(str, range(1, len(self.emails) + 1)):
            return False
        self.emails, self.shown = [self.emails[int(number) - 1]], inf
        return True


def about(sender: str, subject: str) -> tuple[str, str]:
    """An email as Claude calls it, only to compare it with another. Now and then there is a «Re:» of its own."""
    return tidy(sender), tidy(subject).removeprefix("re: ")


def cut(answer: str) -> tuple[str, Reply | None]:
    """What Claude says to the owner, and the reply that it has drafted, if there is one. If there are two, only the
    first: the owner reads one at a time."""
    words, *rest = _REPLY.split(answer)
    if not rest:
        return answer, None
    to, subject, text = (part.strip() for part in rest[:3])
    around = [part.strip() for part in (words, *rest[3::4])]
    return "\n\n".join(filter(None, around)), Reply(to, subject, _without_comma(text))


def _without_comma(text: str) -> str:
    """«Kind regards,» without a name under it does not need a comma."""
    return text.rstrip(" ,\n")
