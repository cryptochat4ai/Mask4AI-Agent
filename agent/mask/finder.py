"""Where the personal data is in a text.

CryptoChat4AI's masking engine finds it. The engine is not in this repo: the agent calls it through an API that is open
to the agent's account only. It reads the text in memory, keeps nothing, and answers with positions.
"""

from dataclasses import dataclass

from ..cc4.server import Refused, Server, Unreachable

LONGEST = 6_000  # characters that the engine reads in one text

UNSURE = "HIDDEN"  # perhaps personal, perhaps not: the engine cannot tell, so it is hidden too
_KINDS = {  # what the engine finds, and what the labels call it
    "NOME": "NAME",
    "NASCITA": "BIRTH_DATE",
    "INDIRIZZO": "ADDRESS",
    "TELEFONO": "PHONE",
    "EMAIL": "EMAIL",
    "CF": "TAX_CODE",
    "DOCUMENTO": "DOCUMENT",
    "TARGA": "PLATE",
    "IBAN": "IBAN",
    "CARTA": "CARD",
    "PIVA": "VAT_NUMBER",
    "AZIENDA": "COMPANY",
    "URL": "LINK",
    "CATASTO": "PROPERTY",
}
KINDS = [*_KINDS.values(), UNSURE]


class NotMasked(Exception):
    """Nobody knows where the personal data is in this text: Claude must not see it."""


class NoEngine(Exception):
    """The masking engine does not do its work: Claude must not see anything."""


@dataclass(frozen=True)
class Found:
    start: int
    end: int
    kind: str
    norm: str  # the same for every way of writing the same thing


@dataclass(frozen=True)
class Checked:
    """A text, and all that there is to hide in it, in the order of the text."""

    text: str
    found: list[Found]


def find(server: Server, text: str) -> Checked:
    if len(text) > LONGEST:
        raise NotMasked(f"it is longer than {LONGEST} characters")
    try:
        answer = server.post("/api/masking/mask", {"text": text})
    except (Refused, Unreachable) as reason:
        raise NoEngine(str(reason)) from reason
    try:
        if answer["other_language"]:
            raise NotMasked("it seems to be in a language other than English and Italian")
        _check_order(answer["found"], len(text))
        return Checked(text, [_found(item, text) for item in answer["found"]])
    except (AttributeError, KeyError, TypeError, ValueError) as reason:
        raise NoEngine("its answer makes no sense") from reason


def _check_order(items: list[dict], length: int) -> None:
    """With a wrong position the agent would hide the wrong words, and show the right ones."""
    done = 0
    for item in items:
        if not done <= item["start"] < item["end"] <= length:
            raise ValueError(f"position {item['start']}-{item['end']}")
        done = item["end"]


def _found(item: dict, text: str) -> Found:
    start, kind, norm = item["start"], _KINDS.get(item["kind"], UNSURE), item["norm"].replace("’", "'")
    if kind == "NAME":
        norm = norm.replace(",", " ")  # «O'Connor, Daniel»
    if kind == "PHONE":
        norm = "".join(filter(str.isdigit, norm))
        if text[start - 1 : start] == "+":  # sometimes the engine leaves it out
            start -= 1
    return Found(start, item["end"], kind, norm)
