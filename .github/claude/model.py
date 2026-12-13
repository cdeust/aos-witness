#!/usr/bin/env python3
"""Print the model of one Claude session of the CI, from models.json beside this file.

The model of each session was written in the workflow that runs it; it is one descriptive file now, read from the
commit of the default branch a run takes its files from (docs/design/journal/201.md):

  model.py review | security-review | bot    prints the model on one line; exit 0, or 2 with the reason on stderr

The file holds exactly the three sessions, each with the identifier of a Claude model: a file with another key,
without one of the three, or with a value that is not such an identifier is refused whole. The value reaches the
command line of Claude Code between quotes, so its alphabet is closed here.

Only the standard library: the job installs nothing.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

MODELS = Path(__file__).with_name("models.json")
SESSIONS = ("review", "security-review", "bot")
# The identifier of a Claude model: `claude-`, then lower-case letters, digits and hyphens.
MODEL = re.compile(r"claude-[a-z0-9]+(-[a-z0-9]+)*")


def models(path: Path = MODELS) -> dict[str, str]:
    """The model of each session; ValueError for a file the rules above refuse."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or set(data) != set(SESSIONS):
        raise ValueError("models.json does not hold exactly the sessions " + ", ".join(SESSIONS))
    for session in SESSIONS:
        if not isinstance(data[session], str) or not MODEL.fullmatch(data[session]):
            raise ValueError(f"models.json: the model of {session} is not the identifier of a Claude model")
    return data


def main(argv: list[str]) -> int:
    if len(argv) != 1 or argv[0] not in SESSIONS:
        sys.stderr.write("usage: model.py " + " | ".join(SESSIONS) + "\n")
        return 2
    try:
        sys.stdout.write(models()[argv[0]] + "\n")
    except (OSError, ValueError, RecursionError) as error:
        sys.stderr.write(f"refused: {error}\n")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
