#!/usr/bin/env python3
"""What a run of a Claude review is, and which pull request it reviewed: the one reader.

The reviews run on `workflow_run`, from the files of the default branch (docs/design/journal/201.md). Such a run
carries the default branch and its commit as `head_branch` and `head_sha`, whatever pull request it reviews, so
nothing GitHub files it under names the pull request. What binds it is its title: the workflow file of the default
branch writes it (`run-name`) from the head branch and the head commit of the request that started it, two values
GitHub gives in the event. A run counts as a review only when GitHub says four things of it that no pull request
writes: the path of its workflow file, the event `workflow_run`, the branch `main`, and that title.

The budget (ci_review_budget.py) and the retry (ci_review_retry.py) import this file by its path; the resolver of
pipeline-after-merge.yml, which stays one script of its own, is held equal to it by a scenario
(features/descriptive/review-runs.feature).

Sources: https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#workflow_run
https://docs.github.com/en/rest/actions/workflow-runs#list-workflow-runs-for-a-workflow
https://docs.github.com/en/rest/commits/commits#list-pull-requests-associated-with-a-commit
"""

from __future__ import annotations

import json
import re
import subprocess
from collections.abc import Callable
from typing import Any

Record = dict[str, Any]
Gh = Callable[[list[str]], str]

# The default branch, whose files a `workflow_run` run takes and to which a reviewed pull request goes.
MAIN = "main"
EVENT = "workflow_run"
# What each review writes, by the name of its workflow file: the first words of its title, the job and the step
# that run the model, and what one model call is spent on (`once`). The scenario pins each against the workflow.
# `once` of claude-review.yml, `head`: one review of each head commit, so the head the resolver merges is always one
# that was reviewed, whatever the number of pushes before it. The owner's decision that lifts the cap of three reviews
# per pull request of ADR-1119: docs/design/journal/232.md.
# `once` of claude-security-review.yml, `pull`: one review per pull request, as the upstream action does; advisory,
# it gives no verdict, so no head waits for it.
REVIEWS: dict[str, Record] = {
    "claude-review.yml": {
        "title": "PR Review",
        "job": "Claude review",
        "step": "PR Review",
        "once": "head",
    },
    "claude-security-review.yml": {
        "title": "Claude security review",
        "job": "Claude security review",
        "step": "Security review",
        "once": "pull",
    },
}
# Who the repository trusts to start a model call by opening a pull request: the relation GitHub computes between the
# author and the repository (`author_association` of the pull request), which no text of the pull request writes.
# Anyone who can read a public repository can open a pull request from one of its branches; only these three are
# granted by the owner. Every other value (CONTRIBUTOR, FIRST_TIME_CONTRIBUTOR, FIRST_TIMER, MANNEQUIN, NONE, or a
# value GitHub adds later) starts no review: a maintainer opens the pull request under his own account instead.
# source: https://docs.github.com/en/graphql/reference/enums#commentauthorassociation
# source: https://docs.github.com/en/rest/commits/commits#list-pull-requests-associated-with-a-commit
TRUSTED = frozenset({"OWNER", "MEMBER", "COLLABORATOR"})
# The job of claude-review.yml that publishes, and the step of it that GitHub marks in success for each verdict.
VERDICT_JOB = "Claude review verdict"
VERDICT_STEPS = {"Verdict approve": "approve", "Verdict block": "block"}
SHA = re.compile(r"[0-9a-f]{40}")
# A branch name holds no space (git check-ref-format), so the two values of a title are read back without doubt.
BOUND = re.compile(r"(?P<branch>\S+) (?P<head>[0-9a-f]{40})")
# source: GitHub REST per_page maximum.
PER_PAGE = 100
# source: operational bound on one `gh api` call, far above its usual second.
GH_TIMEOUT_SECONDS = 60


class RunsError(ValueError):
    """An answer of GitHub does not have the documented shape."""


def gh_api(args: list[str]) -> str:
    done = subprocess.run(
        ["gh", "api", *args],
        capture_output=True,
        text=True,
        check=True,
        timeout=GH_TIMEOUT_SECONDS,
    )
    return done.stdout


def rows(text: str) -> list[Record]:
    found = [json.loads(line) for line in text.splitlines() if line.strip()]
    if any(not isinstance(row, dict) for row in found):
        raise RunsError("protocol")
    return found


def bound_to(file: str, title: Any) -> tuple[str, str] | None:
    """The head branch and the head commit a title of this review names, or None for any other title."""
    prefix = REVIEWS[file]["title"] + " "
    if not isinstance(title, str) or not title.startswith(prefix):
        return None
    match = BOUND.fullmatch(title[len(prefix) :])
    return (match["branch"], match["head"]) if match else None


def review_runs(gh: Gh, repo: str, file: str, since: str) -> list[Record]:
    """The runs of this review that the default branch's file ran, created since `since`, each with what it reviewed.

    `since` is the creation of the pull request asked about: no review of it is older, and the list stays short.
    """
    jq = (
        ".workflow_runs[] | {id, status, conclusion, run_attempt, created_at, "
        "event, path, head_branch, display_title}"
    )
    text = gh(
        [
            f"repos/{repo}/actions/workflows/{file}/runs",
            "--method",
            "GET",
            "--paginate",
            "--jq",
            jq,
            "-f",
            f"event={EVENT}",
            "-f",
            f"branch={MAIN}",
            "-f",
            f"created=>={since}",
            "-f",
            f"per_page={PER_PAGE}",
        ]
    )
    found = []
    for run in rows(text):
        # Asked of GitHub above, and read again here: a filter the API dropped would let a pull request's run in.
        if run.get("event") != EVENT or run.get("head_branch") != MAIN:
            continue
        if run.get("path") != f".github/workflows/{file}":
            continue
        bound = bound_to(file, run.get("display_title"))
        if bound is None:
            continue
        if type(run.get("id")) is not int or type(run.get("run_attempt")) is not int:
            raise RunsError("protocol")
        found.append({**run, "branch": bound[0], "head": bound[1]})
    return found


def pull_of(gh: Gh, repo: str, head: str) -> Record | None:
    """The open pull request of this repository into the default branch whose head is this commit, or None.

    The trust rule of the reviews, in one place: a head in this repository, never a fork; an author the repository
    trusts (`TRUSTED`, as GitHub computes it); no draft; not Dependabot's. A pull request of another author on the same
    head is not counted, so it can neither get a review nor take one from a trusted pull request. None too when two
    trusted pull requests share the head: the review would not know which one it speaks of.
    """
    if not isinstance(head, str) or not SHA.fullmatch(head):
        raise RunsError("protocol")
    jq = (
        ".[] | {number, state, draft, created_at, head: .head.sha, branch: .head.ref, "
        "repo: .head.repo.full_name, base: .base.ref, base_repo: .base.repo.full_name, "
        "author: .user.login, association: .author_association}"
    )
    text = gh([f"repos/{repo}/commits/{head}/pulls?per_page={PER_PAGE}", "--paginate", "--jq", jq])
    pulls = [
        pull
        for pull in rows(text)
        if pull.get("state") == "open"
        and pull.get("head") == head
        and pull.get("repo") == repo
        and pull.get("base") == MAIN
        and pull.get("base_repo") == repo
        and pull.get("association") in TRUSTED
    ]
    if len(pulls) != 1:
        return None
    pull = pulls[0]
    if pull.get("draft") is not False or pull.get("author") == "dependabot[bot]":
        return None
    if type(pull.get("number")) is not int or not isinstance(pull.get("created_at"), str):
        raise RunsError("protocol")
    if not isinstance(pull.get("branch"), str):
        raise RunsError("protocol")
    return pull


def ran_the_model(gh: Gh, repo: str, file: str, run: Record) -> bool:
    """True when the job of this review ran its model step in success, in any attempt of the run.

    `filter=all` gives the jobs of every attempt: a model call paid in a first attempt is paid, whatever a later
    attempt of the same run did. A model step that failed (a rate limit, an error of the action) paid for no review.
    source: https://docs.github.com/en/rest/actions/workflow-jobs#list-jobs-for-a-workflow-run
    """
    names = REVIEWS[file]
    # One id per line, whatever the number of pages.
    jq = (
        f'.jobs[] | select(.name == "{names["job"]}") '
        f'| select(any(.steps[]?; .name == "{names["step"]}" and .conclusion == "success")) | .id'
    )
    text = gh([f"repos/{repo}/actions/runs/{run['id']}/jobs?filter=all&per_page={PER_PAGE}", "--paginate", "--jq", jq])
    jobs = [json.loads(line) for line in text.splitlines() if line.strip()]
    if any(type(job) is not int for job in jobs):
        raise RunsError("protocol")
    return bool(jobs)
