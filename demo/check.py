"""Does Claude see only what it should? Run `python -m demo.check` on the machine where the agent lives.

The emails and the requests of the demo go to the real masking engine, just as the agent sends them, and the result
must be what `emails.toml` says. The engine can change: this is worth a run before every demo.
"""

import sys
from difflib import unified_diff

from agent.cc4.account import Account
from agent.cc4.server import Server
from agent.folder import agent_folder
from agent.mask.finder import NotMasked, find
from agent.mask.labels import Labels
from agent.only_one import only_one

from . import EMAILS, MASKED, REQUESTS


def main() -> int:
    folder = agent_folder()
    texts = [email.whole() for email in EMAILS] + REQUESTS
    with only_one(folder / "agent.lock") as alone:
        if not alone:
            print("The agent is talking with its owner: try again in a few minutes.")
            return 1
        try:
            with Server(Account(folder / "account.json")) as server:
                found = [(text, find(server, text)) for text in texts]
        except NotMasked as reason:
            print(f"Nothing can go to Claude: {reason}")
            return 1

    wrong = 0
    for seen, expected in zip(Labels().hide(found), MASKED, strict=True):
        print("ok   " if seen == expected else "WRONG", expected.partition("\n\n")[0].replace("\n", ", "))
        if seen != expected:
            wrong += 1
            print("\n".join(unified_diff(expected.splitlines(), seen.splitlines(), "expected", "seen", lineterm="")))
    print(f"{len(texts) - wrong} of {len(texts)} texts are as Claude must see them")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
