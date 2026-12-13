#!/usr/bin/env python3
"""Write what a Claude review reads of a pull request, as data, without checking anything of it out.

Runs from the checkout of the default branch's commit, in the model job of claude-review.yml and of
claude-security-review.yml, before the model, with the job's read token and no other secret. The reviewer has no
shell and works in the default branch's checkout: the pull request reaches it only through the files this script
writes under `review-input/` (docs/design/journal/201.md).

  pr.diff      the diff of the pull request as GitHub presents it (CLAUDE.md, Conventions), bounded
  files.txt    the paths it changes, one per line
  head/        with HEAD_FILES=1: the pull request's version of each file it adds or changes
  REVIEW.md    with REVIEW_POLICY=1: the review policy, as the checkout this script runs from holds it

It also says, to the job, whether that input is the whole pull request: `complete` and `cut` in $GITHUB_OUTPUT. The
rule is closed and asks nothing of the model. The input is complete when the diff was not cut, the list of the files
is below the number GitHub stops at, and, with HEAD_FILES=1, every file the pull request leaves in the tree is given
under head/, whatever it holds: a binary below the bound is given as its bytes, and "binary" is no exemption, since
one byte of a file its author writes makes it so. A file the pull request removes has no version at the head, and the
index says so. Anything else is a cut, said in fixed words and numbers: no path, no byte a pull request chose. The
job that publishes renders `block` for a cut, whatever the reviewer answered (.github/claude-review/publish.py), so
an author who hides a file behind a large one obtains no approval (docs/design/journal/201.md, § 4).

Every review reads the whole pull request: nothing here depends on an earlier review, and no diff "since the
previous review" is written. The action runs in agent mode, where the reviewer is given no comment of the pull
request, so a later review cannot know the Blockers of an earlier one; a diff narrowed to the last push would let a
commit beside a Blocker be approved (docs/design/journal/201.md, § 4).

A file of the head is never written under its own name. Claude Code loads some files by their name (CLAUDE.md, a
.claude directory, .mcp.json), wherever in its working directory they sit; a list of the names to refuse would be
open. So the names are made here, `head/0001`, `head/0002`, …, and `head/index.json` says which path each holds:
no name a pull request chooses reaches the disk.

The review policy is the one file here that is not of the pull request, and the one the reviewer follows. The action
restores CLAUDE.md and the .claude directory from the base of a pull request, not REVIEW.md
(src/github/operations/restore-config.ts at the pinned commit): a reviewer that read REVIEW.md in a tree of the head
would be held to the bar its author wrote. So the policy is copied from the working directory of this step, which is
the checkout of the default branch's commit of the run, the commit this script, the managed settings and CLAUDE.md
come from; it is never asked of the API, where a pull request chooses its head and its base branch. A policy that is
absent, a link, not a regular file, above its bound or not UTF-8 fails this step: no review runs without its bar, and
the copy of the head is never a fallback. The pull request's own REVIEW.md, when it changes one, is a file of head/
like any other (docs/design/journal/210.md).

The head is the commit GitHub gave in the event (HEAD_SHA). It is read again after the diff is written: a pull
request whose head moved meanwhile fails this step, and its new head has its own run.

A pull request that carries a terminal control character (ESC, or a C1 control such as CSI U+009B) in its diff, in
a file name or in a text file of its head is refused, by name and closed: nothing of it is given, `refused=true`
tells the job to run no model, and the cut says `the pull request carries terminal control bytes; strip them; no
review was made`, which the publisher renders as `block`. GitHub's client refuses such an answer by itself (gh 2.101:
"the response contains terminal escape sequences"), and this script never passes the option that lets them through:
a diff that holds them is something a reader of a terminal must not receive silently. The characters are looked for
too, whatever the client did; a binary file of the head is data and is not searched (docs/design/journal/232.md).

Any other failure of `gh` exits non-zero with one named line, `CI_REVIEW_GH_FAILED`, its exit code and no byte of its
output: no traceback. Only the standard library.

Sources: https://docs.github.com/en/rest/pulls/pulls#get-a-pull-request
https://docs.github.com/en/rest/pulls/pulls#list-pull-requests-files
https://docs.github.com/en/rest/repos/contents#get-repository-content
"""

from __future__ import annotations

import json
import os
import re
import stat
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from urllib.parse import quote

Gh = Callable[[list[str]], bytes]

SHA = re.compile(r"[0-9a-f]{40}")
# source: operational bound, 4 MiB (half of MAX_HEAD_BYTES): holds pull requests that commit specimen/proof evidence
# JSON files while remaining strictly bounded; any cut above it still forces `Verdict: block`.
MAX_DIFF_BYTES = 4 * 1024 * 1024
# source: operational bounds. A pull request of this repository changes tens of files; one source file is far
# below 512 KiB, and the whole of the head files stays below what a review can read.
MAX_HEAD_FILES = 200
MAX_HEAD_FILE_BYTES = 512 * 1024
MAX_HEAD_BYTES = 8 * 1024 * 1024
# source: GitHub REST per_page maximum.
PER_PAGE = 100
# source: "Responses include a maximum of 3000 files", read 9 December 2026
# (https://docs.github.com/en/rest/pulls/pulls#list-pull-requests-files): a list that long may not be the whole one.
MAX_LISTED_FILES = 3000
# source: operational bound, 64 KiB: the policy of this repository is two kilobytes, and the reviewer reads it whole.
MAX_POLICY_BYTES = 64 * 1024
POLICY = "REVIEW.md"
REMOVED = "removed by the pull request: no version at the head"
# The cut said for a pull request that carries terminal control bytes, in the publisher's alphabet; and the one line
# the reviewer is given in place of its diff.
ESCAPES = "the pull request carries terminal control bytes; strip them; no review was made"
REFUSED_DIFF = b"# REFUSED: the pull request carries terminal control bytes; nothing of it is given.\n"
# The characters that start a terminal control: ESC, and the C1 controls U+0080 to U+009F, the one-character forms
# of ESC Fe (CSI U+009B, OSC U+009D, DCS U+0090, ...), which a terminal may act on too.
# source: ECMA-48 (5th edition, 1991), 5.3 "Control functions" and 8.3, the C1 set; Unicode, General Category Cc.
# They are looked for as characters of the text, never as bytes: the byte 0x9B occurs inside ordinary UTF-8
# characters (ě, ś, ⚛, much CJK), which are no control. gh's own rule was not read (its message alone is).
CONTROL = frozenset(["\x1b", *(chr(code) for code in range(0x80, 0xA0))])
# What gh 2.101 writes when it refuses an answer that holds them.
GH_ESCAPES = b"terminal escape sequences"


class Refused(Exception):
    """The pull request carries terminal control bytes: nothing of it is given."""


class GhFailed(Exception):
    """gh failed for another reason; only its exit code is kept."""

    def __init__(self, code: int) -> None:
        super().__init__(code)
        self.code = code
# source: operational bound on one `gh api` call, far above its usual second.
GH_TIMEOUT_SECONDS = 120
DIFF = "Accept: application/vnd.github.diff"
RAW = "Accept: application/vnd.github.raw"


def controls(text: str) -> bool:
    """True when a text holds a character that starts a terminal control."""
    return not CONTROL.isdisjoint(text)


def answer(done: subprocess.CompletedProcess) -> bytes:
    """The body gh gave, `Refused` when it refused terminal control bytes or the body holds them, `GhFailed` else.

    The body is read as UTF-8, and a byte that is not UTF-8 is no character (`surrogateescape`): it is never taken for
    a control. A file of the head asked raw (RAW) that is not UTF-8 is binary data, given as its bytes like any other
    and never shown as text, so it is not searched: one byte 0x1B in a compiled file is no control sequence.
    """
    if done.returncode != 0:
        if GH_ESCAPES in done.stderr:
            raise Refused()
        raise GhFailed(done.returncode)
    try:
        text = done.stdout.decode("utf-8")
    except UnicodeDecodeError:
        if RAW in done.args:
            return done.stdout
        text = done.stdout.decode("utf-8", errors="surrogateescape")
    if controls(text):
        raise Refused()
    return done.stdout


def gh_api(args: list[str]) -> bytes:
    try:
        done = subprocess.run(["gh", "api", *args], capture_output=True, timeout=GH_TIMEOUT_SECONDS)
    except (OSError, subprocess.TimeoutExpired):
        raise GhFailed(-1) from None
    return answer(done)


def bounded(diff: bytes) -> tuple[bytes, bool]:
    """The diff, or its first bytes behind a line that says what was cut."""
    limit = MAX_DIFF_BYTES
    if len(diff) <= limit:
        return diff, False
    line = (
        f"# TRUNCATED: this diff has {len(diff)} bytes; only its first {limit} follow. "
        "The files after the cut are not reviewed.\n"
    )
    return line.encode() + diff[:limit], True


def head_of(gh: Gh, repo: str, pr: int) -> str:
    return gh([f"repos/{repo}/pulls/{pr}", "--jq", ".head.sha"]).decode().strip()


def changed_files(gh: Gh, repo: str, pr: int) -> list[dict]:
    text = gh(
        [f"repos/{repo}/pulls/{pr}/files?per_page={PER_PAGE}", "--paginate", "--jq", ".[] | {filename, status}"]
    ).decode()
    files = [json.loads(line) for line in text.splitlines() if line.strip()]
    if any(not isinstance(file, dict) or not isinstance(file.get("filename"), str) for file in files):
        raise SystemExit("the files of the pull request do not have the documented shape")
    return files


def write_head(gh: Gh, repo: str, head: str, files: list[dict], out: Path) -> list[dict]:
    """The head version of each file the pull request leaves in the tree, under a name made here; the index."""
    out.mkdir()
    index = []
    total = 0
    number = 0
    for file in files:
        entry = {"path": file["filename"], "status": file.get("status")}
        if file.get("status") == "removed":
            index.append({**entry, "file": None, "why": REMOVED})
            continue
        number += 1
        if number > MAX_HEAD_FILES:
            index.append({**entry, "file": None, "why": "more files than the review reads"})
            continue
        try:
            content = gh(["-H", RAW, f"repos/{repo}/contents/{quote(file['filename'])}?ref={head}"])
        except GhFailed:
            # A submodule, a file above the size the API serves, a path GitHub refuses: said, not guessed.
            index.append({**entry, "file": None, "why": "GitHub did not give its content"})
            continue
        if len(content) > MAX_HEAD_FILE_BYTES or total + len(content) > MAX_HEAD_BYTES:
            index.append({**entry, "file": None, "why": "larger than the review reads"})
            continue
        name = f"{number:04d}"
        (out / name).write_bytes(content)
        total += len(content)
        index.append({**entry, "file": f"review-input/head/{name}", "why": None})
    (out / "index.json").write_text(json.dumps(index, indent=1) + "\n", encoding="utf-8")
    return index


def write_policy(checkout: Path, out: Path) -> None:
    """Copies the review policy of the checkout this step runs in, the default branch's; fails without a whole one."""
    refused = SystemExit(f"{POLICY} of the default branch is not a regular UTF-8 file below {MAX_POLICY_BYTES} bytes")
    try:
        # O_NOFOLLOW: a link at this name is refused, not followed out of the checkout.
        descriptor = os.open(checkout / POLICY, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        raise refused from None
    try:
        # Asked of the open descriptor, before any read: a directory, a pipe or a device is no policy.
        regular = stat.S_ISREG(os.fstat(descriptor).st_mode)
        content = os.read(descriptor, MAX_POLICY_BYTES + 1) if regular else b""
    finally:
        os.close(descriptor)
    if not regular:
        raise refused
    if len(content) > MAX_POLICY_BYTES:
        raise refused
    try:
        content.decode("utf-8")
    except UnicodeDecodeError:
        raise refused from None
    (out / POLICY).write_bytes(content)


def refuse(out: Path) -> list[str]:
    """Nothing of the pull request stays in the input: the fixed line, no file of the head; the cut that says why."""
    for name in ("pr.diff", "files.txt"):
        (out / name).unlink(missing_ok=True)
    head = out / "head"
    if head.is_dir():
        for file in head.iterdir():
            file.unlink()
        head.rmdir()
    (out / "pr.diff").write_bytes(REFUSED_DIFF)
    (out / "files.txt").write_text("", encoding="utf-8")
    print(f"::error title=Claude review input::CI_REVIEW_DIFF_HAS_TERMINAL_ESCAPES: {ESCAPES}")
    return [ESCAPES]


def write_input(gh: Gh, env, out: Path) -> list[str]:
    """Writes the input; returns what was cut of the pull request, in fixed words and numbers, nothing when whole."""
    repo = env["GH_REPO"]
    head = env["HEAD_SHA"]
    if not env["PR"].isdigit() or not SHA.fullmatch(head):
        raise SystemExit("PR is not a number or HEAD_SHA is not a commit")
    pr = int(env["PR"])
    cuts = []
    out.mkdir()
    # Before anything of the pull request is asked for: the policy depends on nothing a pull request writes.
    if env.get("REVIEW_POLICY") == "1":
        write_policy(Path.cwd(), out)
    if head_of(gh, repo, pr) != head:
        raise SystemExit("the head of the pull request is no longer the commit this review was asked for")
    try:
        files = changed_files(gh, repo, pr)
        # A name is given through JSON, where a control byte is escaped: it is looked for in the decoded name.
        if any(controls(file["filename"]) for file in files):
            raise Refused()
        (out / "files.txt").write_text("".join(file["filename"] + "\n" for file in files), encoding="utf-8")
        if len(files) >= MAX_LISTED_FILES:
            cuts.append(f"the list of the files stops at {len(files)}")
        whole = gh(["-H", DIFF, f"repos/{repo}/pulls/{pr}"])
        index = write_head(gh, repo, head, files, out / "head") if env.get("HEAD_FILES") == "1" else None
    except Refused:
        return refuse(out)
    diff, cut = bounded(whole)
    (out / "pr.diff").write_bytes(diff)
    if cut:
        cuts.append(f"pr.diff cut at {MAX_DIFF_BYTES} of {len(whole)} bytes")
    if index is not None:
        kept = [entry for entry in index if entry["why"] != REMOVED]
        missing = sum(1 for entry in kept if entry["file"] is None)
        if missing:
            cuts.append(f"{missing} of {len(kept)} files of the head not given")
    if head_of(gh, repo, pr) != head:
        raise SystemExit("the head of the pull request moved while its diff was written")
    return cuts


def main() -> int:
    """Writes the input, then says to the job whether it is the whole pull request; a cut is no failure of this step."""
    output = os.environ.get("GITHUB_OUTPUT")
    if not output:
        raise SystemExit("GITHUB_OUTPUT is not set: the job could not be told whether the input is complete")
    try:
        cuts = write_input(gh_api, os.environ, Path("review-input"))
    except GhFailed as failed:
        print(f"::error title=Claude review input::CI_REVIEW_GH_FAILED: gh api exited {failed.code}")
        return 1
    said = "; ".join(cuts)
    # `refused`: nothing of the pull request was given, so the job runs no model on this input and its run is no
    # review the budget counts (journal §232).
    refused = "true" if cuts == [ESCAPES] else "false"
    with open(output, "a", encoding="utf-8") as handle:
        handle.write(f"complete={'false' if cuts else 'true'}\ncut={said}\nrefused={refused}\n")
    if cuts:
        note = f"review input incomplete: {said}"
        print(f"::notice title=Claude review input::{note}")
        summary = os.environ.get("GITHUB_STEP_SUMMARY")
        if summary:
            with open(summary, "a", encoding="utf-8") as handle:
                handle.write(note + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
