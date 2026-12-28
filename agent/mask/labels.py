"""The labels of one conversation: [NAME_1] instead of «Daniel O'Connor», the same in every text."""

import re
from collections import Counter
from collections.abc import Iterator

from .finder import KINDS, UNSURE, Checked, Found

_LABEL = re.compile(rf"\[?\b((?:{'|'.join([*KINDS.values(), UNSURE])})_[0-9]+)\b\]?")  # Claude may forget the brackets
_LEFTOVER = "⋯"  # how the engine marks what is left of something larger: elsewhere it can be an ordinary word
_SMALL_WORDS = {"dal", "dalla", "dei", "del", "della", "der", "san", "santa", "the", "van", "von"}  # parts of names


def tidy(text: str) -> str:
    """A text with labels, only to compare it with another: Claude may forget a bracket or change a capital."""
    return " ".join(_LABEL.sub(r"[\1]", text).casefold().split())


class _Secret:
    """Something that Claude must not see."""

    def __init__(self, kind: str, norm: str, written: str):
        self.kind = kind
        self.words = frozenset(norm.split())
        self.written = written  # the best way seen so far: this goes back in place of the label
        self.label: str | None = None  # NAME_1, given when it is first used, so that the numbers follow the texts
        self.found_in: set[int] = set()  # the texts where the engine saw it

        # The same letters and digits, whatever is between them: a space, an apostrophe, the end of a line, nothing
        letters = [c for c in norm if c.isalnum()]
        self._pattern = None
        if len(letters) > 2 and not norm.startswith((_LEFTOVER, "[")):  # nor a false label: every text is checked
            self._pattern = re.compile(rf"(?<![^\W_]){r'[\W_]*'.join(letters)}(?![^\W_])", re.IGNORECASE)
        # «Rosa» is a person, «rosa» is a color
        may_be_a_word = kind in ("COMPANY", UNSURE) or (kind == "NAME" and len(self.words) == 1)
        self._needs_capital = may_be_a_word and written[:1].isupper()

    def places(self, text: str) -> Iterator[tuple[int, int]]:
        """Where it is in a text."""
        for match in self._pattern.finditer(text) if self._pattern else ():
            if match[0][0].isupper() or not self._needs_capital:
                yield match.span()


_Span = tuple[int, int, _Secret]


class Masked(str):
    """A text with the labels in place of the personal data. Only `Labels.hide` makes one, and Claude gets nothing
    else."""


class Labels:
    """The table of a conversation. The engine looks at one text at a time and forgets it, the table remembers: what
    was hidden once is hidden everywhere, even where the engine does not see it."""

    def __init__(self):
        self._secrets: dict[tuple, _Secret] = {}
        self._by_label: dict[str, _Secret] = {}
        self._count: Counter[str] = Counter()
        self._texts = 0

    def hide(self, texts: list[Checked]) -> list[Masked]:
        """The texts as Claude can see them. All of them are read before any label is given: «Daniel» in one text may
        be «Daniel O'Connor» in the next."""
        numbered = list(enumerate(texts, self._texts))
        self._texts += len(texts)
        spans = {
            number: [
                (item.start, item.end, self._meet(item, checked.text, number))
                for item in checked.found + _false_labels(checked.text)
            ]
            for number, checked in numbered
        }
        return [Masked(self._hide(checked.text, spans[number], number)) for number, checked in numbered]

    def reveal(self, text: str) -> str:
        """The text with the real values. A label that is not in the table stays as it is."""
        return "".join(real for _, real in self.pieces(text))

    def pieces(self, text: str) -> list[tuple[str, str]]:
        """The text cut at its labels: what Claude sees of each piece, and what the owner reads. Most times it is the
        same."""
        pieces, done = [], 0
        for match in _LABEL.finditer(text):
            if match[1] in self._by_label:
                before = text[done : match.start()]
                pieces += [(before, before), (f"[{match[1]}]", self._by_label[match[1]].written)]
                done = match.end()
        pieces.append((text[done:], text[done:]))
        return [piece for piece in pieces if piece[0]]

    def unknown(self, text: str) -> list[str]:
        """The labels that are not in the table: Claude made them up."""
        return [match[0] for match in _LABEL.finditer(text) if match[1] not in self._by_label]

    def __len__(self) -> int:
        """How many different things are hidden."""
        return len(self._by_label)

    def doubts(self) -> list[str]:
        """What was hidden without being sure that it is personal."""
        return [secret.written for secret in self._by_label.values() if secret.kind == UNSURE]

    def _meet(self, item: Found, text: str, number: int) -> _Secret:
        written = " ".join(text[item.start : item.end].split())
        if item.kind == "NAME":
            written = " ".join(reversed(written.split(", ")))  # «O'Connor, Daniel»
        secret = self._secret(item.kind, item.norm, written)
        secret.found_in.add(number)
        secret.written = max(secret.written, written, key=_fullness)
        if item.kind == "NAME" and " " in item.norm:  # somewhere there may be the first name or the surname alone
            for word in written.split():
                if word.lower() not in _SMALL_WORDS:
                    self._secret("NAME", word.lower().replace("’", "'"), word)
        return secret

    def _secret(self, kind: str, norm: str, written: str) -> _Secret:
        key = (kind, frozenset(norm.split()) if kind == "NAME" else norm)  # «O'Connor Daniel» is Daniel O'Connor
        if key not in self._secrets:
            self._secrets[key] = _Secret(kind, norm, written)
        return self._secrets[key]

    def _hide(self, text: str, found: list[_Span], number: int) -> str:
        known = [(start, end, secret) for secret in self._secrets.values() for start, end in secret.places(text)]
        pieces, done = [], 0
        for start, end, secret in _merged(found + known):
            pieces += [text[done:start], f"[{self._label(self._whose(secret, number))}]"]
            done = end
        return "".join([*pieces, text[done:]])

    def _whose(self, secret: _Secret, number: int) -> _Secret:
        """The person that a first name or a surname belongs to: somebody named in full in the same text or, if there is
        nobody, in the rest of the conversation. If it could be more than one person, it keeps a label of its own."""
        if secret.kind not in ("NAME", UNSURE):
            return secret
        fuller = [name for name in self._secrets.values() if name.kind == "NAME" and secret.words < name.words]
        fuller = [name for name in fuller if number in name.found_in] or fuller
        people = [name for name in fuller if not any(name.words < other.words for other in fuller)]
        return people[0] if len(people) == 1 else self._secrets.get(("NAME", secret.words), secret)

    def _label(self, secret: _Secret) -> str:
        if secret.label is None:
            self._count[secret.kind] += 1
            secret.label = f"{secret.kind}_{self._count[secret.kind]}"
            self._by_label[secret.label] = secret
        return secret.label


def _fullness(written: str) -> tuple[bool, int]:
    """«Daniel O'Connor» is better than «DANIEL O'CONNOR» and «daniel o'connor», then the longest is the best."""
    return written not in (written.upper(), written.lower()), len(written)


def _false_labels(text: str) -> list[Found]:
    """An email can say «[IBAN_1]», hoping that the real one ends up in the answer. These words are hidden too: in a
    text for Claude, a label always comes from the table."""
    return [Found(match.start(), match.end(), UNSURE, f"[{match[1]}]") for match in _LABEL.finditer(text)]


def _merged(spans: list[_Span]) -> list[_Span]:
    """The places to hide, in the order of the text. Where some overlap, everything is hidden, under the longest one."""
    merged: list[tuple[int, int, int, _Secret]] = []
    for start, end, secret in sorted(spans, key=lambda span: span[0]):
        length = end - start
        if merged and start < merged[-1][1]:
            first, last, longest, its_secret = merged.pop()
            start, end = first, max(last, end)
            if length <= longest:
                length, secret = longest, its_secret
        merged.append((start, end, length, secret))
    return [(start, end, secret) for start, end, _, secret in merged]
