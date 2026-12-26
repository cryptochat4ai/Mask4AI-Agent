"""The folder with all that the agent needs: `~/.mask4ai`, or the one in MASK4AI_FOLDER."""

import os
from pathlib import Path


def agent_folder() -> Path:
    return Path(os.environ.get("MASK4AI_FOLDER") or Path.home() / ".mask4ai")
