"""How long the agent stays in the chat."""

import logging
import time
from collections.abc import Callable

from .cc4.chat import Message, OwnerChat
from .cc4.server import Unreachable

log = logging.getLogger(__name__)

PAUSE = 2  # seconds between one look at the chat and the next, during a conversation
LONGEST_PAUSE = 60  # when the server does not answer, the pause doubles up to here
QUIET = 15 * 60  # a conversation ends after this long without new messages
LONGEST = 60 * 60  # and in any case after this long: the next check starts another one


def talk(
    chat: OwnerChat,
    answer: Callable[[Message], str],
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    """Answer the new messages. If there were any, stay for the rest of the conversation; otherwise leave at once.
    Returns how many messages were answered."""
    started = clock()
    last_heard = None  # when the owner last wrote
    answered = 0
    pause = PAUSE
    while True:
        try:
            for message in chat.new_messages():
                last_heard = clock()
                chat.reply(answer(message))
                answered += 1
                log.info("answered message %s", message.id)
            pause = PAUSE
        except Unreachable as reason:
            if last_heard is None:
                raise  # nobody is waiting: the next check will try again
            pause = min(pause * 2, LONGEST_PAUSE)
            log.warning("next look at the chat in %s seconds: %s", pause, reason)
        now = clock()
        if last_heard is None or now - last_heard > QUIET or now - started > LONGEST:
            return answered
        sleep(pause)
