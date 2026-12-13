#!/usr/bin/env python3
"""Publish the answer of the Claude review as one pull request comment, and say its verdict to the workflow.

Runs in the job `Claude review verdict` of .github/workflows/claude-review.yml, after the review, with no model, no
identity token and no secret but the job's token, from the files of the default branch's commit
(docs/design/journal/201.md). The reviewer posts nothing itself: it returns JSON (`--json-schema`), which is
untrusted, since a prompt injected by the diff can shape it. This script

  - checks it against review.schema.json (beside this file), with the checker of the security review's publisher;
  - writes every field of it as one code span on one line, where GitHub renders no link, image, HTML or mention;
  - gives the whole comment to the guard of the comments (comment-guard.py, beside this file), which refuses a
    mention, a line `Verdict:` anywhere but the last one after the link of this run, and the shape of a credential;
  - posts it, and only then writes the verdict to $GITHUB_OUTPUT.

The verdict the merge resolver reads is not this comment: it is the step of the workflow that GitHub marks in
success for the value written here (`Verdict approve`, `Verdict block`). A verdict is `block` whenever the answer
holds a blocker, whatever its field `verdict` says.

A verdict is `block` too whenever the reviewer was not given the whole pull request, whatever it answered. The writer
of the input (scripts/ci_review_input.py) says it to the job: INPUT_COMPLETE is `true` and INPUT_CUT empty for a
whole input, and nothing else lets an `approve` through. A cut, a missing value or one that is not in the writer's
words gives `block` with the fixed line `review input incomplete: <what was cut>`: an author who hides a file behind
a large one obtains no approval, and the rule asks nothing of the model (docs/design/journal/201.md, § 4).

  publish.py render    reads the JSON on stdin and HEAD_SHA, INPUT_COMPLETE, INPUT_CUT; prints the comment;
                       exit 0, or 2 when refused
  publish.py post      reads REVIEW, PR, HEAD_SHA, INPUT_COMPLETE, INPUT_CUT, INPUT_REFUSED, GITHUB_REPOSITORY; posts the
                       comment with gh and writes
                       `verdict`; a refused answer posts a fixed notice, writes the reason to GITHUB_STEP_SUMMARY and
                       no verdict; exit 0, 2 when PR is not a number (nothing posted), or 3 when gh fails (no verdict)

Only the standard library: the job installs nothing.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import sys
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


# One checker of a schema, one code span and one way to post for the two publishers; one guard for every comment.
shared = _load("security_publish", HERE.parent / "claude-security-review" / "publish.py")
guard = _load("comment_guard", HERE / "comment-guard.py")

SCHEMA = HERE / "review.schema.json"
Refused = shared.Refused
# source: GitHub refuses an issue comment body above 65,536 characters; the margin keeps the header and the last lines.
MAX_BODY = 60_000
REFUSED = (
    "### Claude review\n\nThe review returned an output that failed validation; "
    "nothing of it is published and it gives no verdict. The job summary says why.\n"
)
SHA = re.compile(r"[0-9a-f]{40}")
# What the writer of the input says of a cut: its own fixed words and numbers, never a path or a byte of the pull
# request. A value outside this alphabet is not the writer's, and is not published.
CUT = re.compile(r"[a-z0-9 .;]{1,200}")
UNSAID = "the writer of the input did not say that it is complete"


def span(text: str) -> str:
    """The code span of the security review's publisher, with `(at)` for its full-width at sign.

    The guard reads a comment as it reads (NFKC), where a full-width at sign is an at sign again: before a letter
    it would be a mention, and the guard would refuse the whole comment.
    """
    return shared.span(text).replace("＠", "(at)")


def parse(raw: str) -> dict[str, Any]:
    try:
        data = json.loads(raw, parse_constant=shared._no_constant)
    except (ValueError, RecursionError) as error:
        raise Refused(f"$: not JSON ({type(error).__name__})") from None
    shared.check(data, json.loads(SCHEMA.read_text(encoding="utf-8")))
    return data


def incomplete(env) -> str | None:
    """What was cut of the input of the review, in the writer's words; None for an input said to be whole."""
    complete, cut = env.get("INPUT_COMPLETE", ""), env.get("INPUT_CUT", "")
    if complete == "true" and cut == "":
        return None
    if complete == "false" and CUT.fullmatch(cut):
        return cut
    return UNSAID


def verdict_of(review: dict[str, Any], env) -> str:
    """`block` for a blocker or for an input that is not the whole pull request; else what the reviewer answered."""
    return "block" if review["blockers"] or incomplete(env) is not None else review["verdict"]


def render(review: dict[str, Any], env) -> str:
    link = guard.run_link()
    if link is None:
        raise Refused("no run to link the verdict to")
    head = env.get("HEAD_SHA", "")
    if not SHA.fullmatch(head):
        raise Refused("the head of the review is not what the workflow writes")
    blockers, notes = review["blockers"], review["notes"]
    parts = [f"### Claude review\n\nReview of commit `{head}`.\n\n{span(review['summary'])}\n"]
    parts.append("\n**Blockers**\n" if blockers else "\nNo blocker.\n")
    size = sum(len(part) for part in parts)
    for index, blocker in enumerate(blockers, start=1):
        part = (
            f"\n{index}. {span(blocker['file'] + ':' + str(blocker['line']))} {span(blocker['title'])}\n\n"
            f"   {span(blocker['description'])}\n"
        )
        if size + len(part) > MAX_BODY:
            parts.append(f"\n(cut: {len(blockers) - index + 1} more blockers did not fit in one comment)\n")
            break
        parts.append(part)
        size += len(part)
    if notes:
        parts.append("\n**Notes, no action before merge**\n\n" + "".join(f"- {span(note)}\n" for note in notes))
    cut = incomplete(env)
    if cut is not None:
        parts.append(f"\nreview input incomplete: {cut}\n\nThe reviewer did not read the whole pull request.\n")
    parts.append(f"\n{link}\nVerdict: {verdict_of(review, env)}\n")
    body = "".join(parts)
    reason = guard.decide({"tool_name": guard.TRACKING, "tool_input": {"body": body}})
    if reason is not None:
        raise Refused("the guard of the comments refused the comment")
    return body


# The comment of a pull request the writer of the input refused (terminal control characters, journal §232): no model
# ran, nothing of the pull request is quoted, and the verdict is `block`.
REFUSED_INPUT = (
    "### Claude review\n\nreview input refused: the pull request carries terminal control bytes; strip them; "
    "no review was made.\n"
)


def refused_input(env) -> str:
    """The comment for a refused input, with the link of the run and the verdict; the guard judges it too."""
    link = guard.run_link()
    if link is None:
        raise Refused("no run to link the verdict to")
    body = f"{REFUSED_INPUT}\n{link}\nVerdict: block\n"
    if guard.decide({"tool_name": guard.TRACKING, "tool_input": {"body": body}}) is not None:
        raise Refused("the guard of the comments refused the comment")
    return body


def write_verdict(verdict: str) -> None:
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
        out.write(f"verdict={verdict}\n")


def main(argv: list[str]) -> int:
    env = os.environ
    if argv == ["render"]:
        try:
            sys.stdout.write(render(parse(sys.stdin.read()), env))
        except (Refused, OSError, re.error) as error:
            sys.stderr.write(f"refused: {error}\n")
            return 2
        return 0
    if argv == ["post"]:
        if not env.get("PR", "").isdigit():
            shared.summary("The review was not posted: PR is not a number.")
            return 2
        # Only the writer's own word, `true`, says that no model ran: the verdict is then `block`, whatever else.
        if env.get("INPUT_REFUSED") == "true":
            try:
                body = refused_input(env)
            except Refused as error:
                shared.summary(f"The comment of a refused input was refused: `{error}`.")
                return shared.post(REFUSED)
            shared.summary("review input refused: the pull request carries terminal control bytes")
            code = shared.post(body)
            if code == 0:
                write_verdict("block")
            return code
        try:
            review = parse(env.get("REVIEW", ""))
            body = render(review, env)
        except (Refused, OSError, re.error) as error:
            reason = str(error) if isinstance(error, Refused) else type(error).__name__
            shared.summary(f"The output of the review was refused: `{reason}`.")
            return shared.post(REFUSED)
        cut = incomplete(env)
        if cut is not None:
            shared.summary(f"review input incomplete: {cut}")
        code = shared.post(body)
        if code == 0:
            write_verdict(verdict_of(review, env))
        return code
    sys.stderr.write("usage: publish.py render | post\n")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
