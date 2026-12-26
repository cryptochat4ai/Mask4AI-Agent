"""Does Claude see only what it should? Run `python -m demo.check` on the machine where the agent lives.

The emails and the requests of the demo go to the real masking engine, just as the agent sends them, and the result
must be what `emails.toml` says. The engine can change: this is worth a run before every demo.
"""

import sys
from difflib import unified_diff

from agent.mask.finder import NoEngine, NotMasked, find
from agent.mask.labels import Labels

from . import EMAILS, MASKED, REQUESTS
from .login import as_the_agent


def main() -> int:
    texts = [email.whole() for email in EMAILS] + REQUESTS
    try:
        with as_the_agent() as server:
            checked = [find(server, text) for text in texts]
    except (NoEngine, NotMasked) as reason:
        print(f"Nothing can go to Claude: {type(reason).__name__}: {reason}")
        return 1

    wrong = 0
    for seen, expected in zip(Labels().hide(checked), MASKED, strict=True):
        print("ok   " if seen == expected else "WRONG", expected.partition("\n\n")[0].replace("\n", ", "))
        if seen != expected:
            wrong += 1
            print("\n".join(unified_diff(expected.splitlines(), seen.splitlines(), "expected", "seen", lineterm="")))
    print(f"{len(texts) - wrong} of {len(texts)} texts are as Claude must see them")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
