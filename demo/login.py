"""The agent's account, for the programs of the demo that need the real masking engine."""

import sys
from collections.abc import Iterator
from contextlib import contextmanager

from agent.cc4.account import Account
from agent.cc4.server import Server
from agent.folder import agent_folder
from agent.only_one import only_one


@contextmanager
def as_the_agent() -> Iterator[Server]:
    """The CryptoChat4AI server, logged in with the agent's account. Only one program at a time may use it."""
    with only_one(agent_folder() / "agent.lock") as alone:
        if not alone:
            sys.exit("The agent is talking with its owner: try again in a few minutes.")
        with Server(Account(agent_folder() / "account.json")) as server:
            yield server
