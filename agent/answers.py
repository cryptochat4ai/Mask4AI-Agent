"""What the agent does with a message from its owner."""

from .cc4.chat import Message

HELP = "I'm Mask4AI Agent. For now I only understand «ping»: reading your emails comes next."


def answer(message: Message) -> str:
    if _command(message) == "ping":
        return "pong"
    return HELP


def _command(message: Message) -> str:
    """The text without capitals, extra spaces and final punctuation. Forwarded words are never a command: the owner
    passes them on, but somebody else wrote them."""
    if message.forwarded:
        return ""
    return " ".join(message.text.casefold().split()).rstrip(" .!?…")
