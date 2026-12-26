"""The demo without the chat: `python -m demo.ask [request]...` on the machine where the agent lives.

The six emails come from `emails.toml`, as if they had just arrived. The masking engine and Claude are the real ones.
For each request it prints what the owner reads, and then what Claude saw.
"""

import sys
from datetime import datetime

from agent.assistant import Assistant
from agent.cc4.chat import Message
from agent.cc4.memory import Memory
from agent.claude import Claude
from agent.folder import agent_folder
from agent.sources.email import Email

from . import EMAILS, REQUESTS
from .login import as_the_agent


class Inbox:
    def since(self, moment: datetime) -> list[Email]:
        return EMAILS


def main() -> int:
    with as_the_agent() as server:
        memory = Memory(agent_folder() / "memory.json")
        memory.review = False  # only here: nothing is saved
        assistant = Assistant(server, memory, Inbox(), Claude(), print)
        for request in sys.argv[1:] or REQUESTS:
            for text in (request, "show"):
                print(f"\n>>> {text}\n\n{assistant.answer(Message(0, text, forwarded=False))}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
