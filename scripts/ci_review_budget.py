#!/usr/bin/env python3
"""Find the pull request a review was asked for, and say whether what it would review was already reviewed.

Runs from the checkout of the default branch's commit, in the first job of claude-review.yml and of
claude-security-review.yml, before the model. Those workflows run on `workflow_run`, from the files of the default
branch (docs/design/journal/201.md): the request that started them is a file of the pull request, so nothing of it
is believed but the head commit GitHub gives in the event. From that commit this script reads, by the API, the one
open pull request of this repository whose head it is and whose author the repository trusts (ci_review_runs.py,
`pull_of`: no fork, an author GitHub calls OWNER, MEMBER or COLLABORATOR, no draft, not Dependabot's). Without one,
no review runs, and no model is called.

It then reads workflow-run metadata only: no content of the pull request, no comment, no label. A model call is
spent once (`once` of ci_review_runs.REVIEWS, docs/design/journal/232.md):

- claude-review.yml, once per head commit. The review runs unless another run of the default branch's file, bound by
  its title to this head and created since the pull request was, ran its model step in success, in any attempt. A
  new head is reviewed again, without a count: the head the resolver merges is always one that was reviewed. A
  request asked again for the same head (reopened, marked ready, a request run started again, a request file that
  asks on more events) pays nothing. The run itself is not counted: "Re-run all jobs" of a review run, which only an
  account with write access can do, is the maintainer's explicit request for a new review of the head.
- claude-security-review.yml, once per pull request: the same count on the runs bound to its head branch.

Writes `pr` and `skip` to $GITHUB_OUTPUT, and nothing else: no round, no cap, and nothing of an earlier review, since
every review reads the whole pull request (docs/design/journal/201.md, § 4). `skip` is `false` only for a trusted
pull request whose head (or, for the security review, whose pull request) has no review yet. Any API or protocol
error exits non-zero with one named line (CI_REVIEW_BUDGET_GH_FAILED, CI_REVIEW_BUDGET_PROTOCOL), no traceback and no
silent fallback to "review".

Sources: https://docs.github.com/en/rest/actions/workflow-runs#list-workflow-runs-for-a-workflow
https://docs.github.com/en/rest/actions/workflow-jobs#list-jobs-for-a-workflow-run
"""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

# Python runs this file with -I, which keeps its directory off the import path: the one reader of the review runs
# is loaded by its path, beside this file.
_spec = importlib.util.spec_from_file_location("ci_review_runs", Path(__file__).with_name("ci_review_runs.py"))
assert _spec is not None and _spec.loader is not None
runs_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(runs_module)

Record = dict[str, Any]
REVIEWS = runs_module.REVIEWS


def already(file: str) -> str:
    """Why no review runs, when one was already given."""
    if REVIEWS[file]["once"] == "head":
        return "this head commit was already reviewed; a new push is reviewed, and a maintainer may re-run all jobs"
    return "this pull request already had its security review, which runs once per pull request"


def bound(file: str, run: Record, pull: Record, head: str) -> bool:
    """True when a run of this review spent the call this request would spend: on this head, or on this pull request."""
    if REVIEWS[file]["once"] == "head":
        return run["head"] == head
    return run["branch"] == pull["branch"]


def budget(gh, repo: str, file: str, head: str, run_id: int) -> Record:
    pull = runs_module.pull_of(gh, repo, head)
    if pull is None:
        return {"pr": "", "skip": "true"}
    earlier = [
        run
        for run in runs_module.review_runs(gh, repo, file, pull["created_at"])
        if run["id"] != run_id and bound(file, run, pull, head)
    ]
    reviewed = any(runs_module.ran_the_model(gh, repo, file, run) for run in earlier)
    return {"pr": pull["number"], "skip": "true" if reviewed else "false"}


def output_file(env) -> str:
    """$GITHUB_OUTPUT, accepted only inside the runner's temporary directory.

    The runner creates the file under $RUNNER_TEMP/_runner_file_commands; a path
    anywhere else is not the runner's and is refused (CodeQL py/path-injection).
    source: https://docs.github.com/en/actions/reference/workflows-and-actions/variables
    """
    base = os.path.realpath(env["RUNNER_TEMP"])
    path = os.path.realpath(env["GITHUB_OUTPUT"])
    if not path.startswith(base + os.sep):
        raise SystemExit("GITHUB_OUTPUT is outside RUNNER_TEMP")
    return path


def main() -> int:
    env = os.environ
    file = env["REVIEW_FILE"]
    if file not in REVIEWS:
        raise SystemExit("REVIEW_FILE names no review")
    # A failure of gh or an answer of another shape is one named line, never a traceback: no review runs.
    try:
        result = budget(runs_module.gh_api, env["GH_REPO"], file, env["HEAD_SHA"], int(env["RUN_ID"]))
    except subprocess.CalledProcessError as failed:
        print(f"::error title=Claude review budget::CI_REVIEW_BUDGET_GH_FAILED: gh api exited {failed.returncode}")
        return 1
    except subprocess.TimeoutExpired:
        print("::error title=Claude review budget::CI_REVIEW_BUDGET_GH_FAILED: gh api timed out")
        return 1
    except ValueError:
        print("::error title=Claude review budget::CI_REVIEW_BUDGET_PROTOCOL: an answer of GitHub has another shape")
        return 1
    with open(output_file(env), "a", encoding="utf-8") as out:
        for key, value in result.items():
            out.write(f"{key}={value}\n")
    if result["pr"] == "":
        print(
            "::notice title=Claude review not run::no open pull request of this repository by an author it trusts "
            "has this head"
        )
    elif result["skip"] == "true":
        print(f"::notice title=Claude review not run::{already(file)}")
    else:
        print(f"Claude review of pull request {result['pr']}: go")
    return 0


if __name__ == "__main__":
    sys.exit(main())
