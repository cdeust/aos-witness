#!/usr/bin/env python3
"""The fields of the receipt of a Claude review: the tally by severity and the Codex reviews of the head.

Runs in the job `Claude review verdict` of .github/workflows/claude-review.yml, after the publisher, from the files of
the default branch's commit (docs/design/journal/219.md). The job `attest` of that workflow signs the receipt, with no
checkout: what it signs comes from the outputs this script and the publisher write, each held there by a closed
pattern.

Nothing here reads a word of the model as it came: the answer is checked by the publisher's own `parse`, and the
verdict is the publisher's own `verdict_of` on it. This script refuses to write when that verdict is not the one the
publisher wrote (VERDICT), so the receipt never says another verdict than the step the resolver reads.

The Codex reviews of the head are counted, never read: a review of the pull request by the app's account (its login,
type and id, observed on 1 December 2026, docs/infrastructure.md "The Codex verdict") whose `commit_id` is the head.
A read that fails is `unread`, never a failure: the count informs, and decides nothing.

  receipt.py fields    reads REVIEW, VERDICT, INPUT_COMPLETE, INPUT_CUT, PR, HEAD_SHA, GH_TOKEN, GITHUB_REPOSITORY;
                       writes `blockers`, `notes` and `codex` to $GITHUB_OUTPUT; exit 0, or 2 when refused (nothing
                       written)

Only the standard library: the job installs nothing.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent


def _load(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(str(path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


publish = _load("claude_review_publish", HERE / "publish.py")

# source: the account of the Codex app, observed on 1 December 2026 (docs/infrastructure.md, "The Codex verdict").
CODEX = {"login": "chatgpt-codex-connector[bot]", "type": "Bot", "id": 199175422}
UNREAD = "unread"
# source: operational cap; one paginated read of the reviews of one pull request.
GH_TIMEOUT_SECONDS = 30
SHA = re.compile(r"[0-9a-f]{40}")
NUMBER = re.compile(r"[1-9][0-9]{0,9}")
REPOSITORY = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")


def codex_of_head(pages: Any, head: str) -> int:
    """The number of reviews by the Codex app bound to this head, from the pages `gh api --slurp` gives."""
    if not isinstance(pages, list) or not all(isinstance(page, list) for page in pages):
        raise ValueError("not pages of reviews")
    count = 0
    for review in (row for page in pages for row in page):
        user = review.get("user") if isinstance(review, dict) else None
        if not isinstance(user, dict):
            raise ValueError("a review without its account")
        if all(type(user.get(key)) is type(value) and user.get(key) == value for key, value in CODEX.items()):
            count += review.get("commit_id") == head
    return count


def read_codex(env) -> str:
    """The count of Codex reviews of the head, or `unread` when GitHub could not be read."""
    repository, pr, head = env.get("GITHUB_REPOSITORY", ""), env.get("PR", ""), env.get("HEAD_SHA", "")
    if not (REPOSITORY.fullmatch(repository) and NUMBER.fullmatch(pr) and SHA.fullmatch(head)):
        return UNREAD
    try:
        with tempfile.TemporaryDirectory() as scratch:
            # A closed environment: the token, the path, and a config directory of its own (as the publisher posts).
            done = subprocess.run(
                ["gh", "api", "--paginate", "--slurp", f"repos/{repository}/pulls/{pr}/reviews?per_page=100"],
                env={
                    "PATH": env.get("PATH", "/usr/bin:/bin"),
                    "GH_TOKEN": env.get("GH_TOKEN", ""),
                    "GH_CONFIG_DIR": scratch,
                    "GH_PROMPT_DISABLED": "1",
                },
                capture_output=True,
                text=True,
                timeout=GH_TIMEOUT_SECONDS,
                check=False,
            )
        if done.returncode != 0:
            return UNREAD
        return str(codex_of_head(json.loads(done.stdout), head))
    except (OSError, subprocess.SubprocessError, ValueError, RecursionError):
        # Never print what gh wrote.
        return UNREAD


def fields(review: dict[str, Any], env) -> dict[str, str]:
    """The verdict of the publisher and the tally by severity of the answer it checked."""
    return {
        "verdict": publish.verdict_of(review, env),
        "blockers": str(len(review["blockers"])),
        "notes": str(len(review["notes"])),
    }


def main(argv: list[str], env=os.environ) -> int:
    if argv != ["fields"]:
        sys.stderr.write("usage: receipt.py fields\n")
        return 2
    try:
        review = publish.parse(env.get("REVIEW", ""))
    except publish.Refused as error:
        sys.stderr.write(f"refused: {error}\n")
        return 2
    said = fields(review, env)
    if said["verdict"] != env.get("VERDICT", ""):
        sys.stderr.write("refused: the verdict of the answer is not the one the publisher wrote\n")
        return 2
    with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
        out.write(f"blockers={said['blockers']}\nnotes={said['notes']}\ncodex={read_codex(env)}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
