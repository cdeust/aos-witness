# Copyright (c) 2026 Clement Deust. MIT: see LICENSE.
# Canonical definitions only, not a fork of the merge workflow.
# https://github.com/cdeust/architect-os/blob/2b881b0023375e9171b39c4c50a51476d85ab6ea/.github/workflows/pipeline-after-merge.yml
# Recheck by running verify_origin.py against that checkout.
from __future__ import annotations
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile


class PostMergeError(Exception):
    """The event cannot authorize a protected merge or a tested commit."""


def require(condition, message):
    if not condition:
        raise PostMergeError(message)


def full_sha(value):
    require(
        isinstance(value, str) and re.fullmatch(r"[0-9a-f]{40}", value),
        "GitHub did not return a full commit SHA",
    )
    return value


def _validate_run(run, repository):
    require(isinstance(run, dict), "missing workflow_run")
    require(run.get("event") == "pull_request", "source event is not pull_request")
    require(
        run.get("status") == "completed" and run.get("conclusion") == "success",
        "source Pipeline did not complete successfully",
    )
    require(
        run.get("head_repository", {}).get("full_name") == repository,
        "source head repository differs",
    )
    require(
        run.get("path") == ".github/workflows/gate.yml" and run.get("name") == "gate",
        "source workflow differs",
    )
    require(
        run.get("head_branch") not in (None, "", "main"),
        "source must be a PR branch outside main",
    )
    require(type(run.get("id")) is int and run["id"] > 0, "invalid source run ID")
    require(
        type(run.get("run_attempt")) is int and run["run_attempt"] > 0,
        "invalid source run attempt",
    )
    full_sha(run.get("head_sha"))


def _validate_jobs(jobs):
    # Owner rule 2026-10-29: the required jobs are the tests and their
    # aggregate `merge`; the Claude verdict is read by
    # _review_approves. Overall success alone accepts skipped jobs.
    # source: the jobs of .github/workflows/gate.yml of this repository.
    required = ["gate-linux", "gate-macos"]
    for name in required:
        matching = [job for job in jobs if job.get("name") == name]
        require(
            len(matching) == 1, f"source merge gate requires exactly one {name} job"
        )
        job = matching[0]
        allowed = job.get("conclusion") == "success"
        require(
            job.get("status") == "completed" and allowed,
            f"source merge gate requires completed {name}",
        )


def _pr_identity(pr, repository, head):
    require(
        pr.get("head", {}).get("repo", {}).get("full_name") == repository,
        "PR head repository differs",
    )
    require(
        pr.get("base", {}).get("repo", {}).get("full_name") == repository
        and pr.get("base", {}).get("ref") == "main",
        "PR base is not this main",
    )
    require(pr.get("head", {}).get("sha") == head, "PR head advanced after testing")


RECEIPT_SIGNER = ".github/workflows/gate-run.yml"


RECEIPT_REF = "refs/heads/main"


RECEIPT_PREDICATE = "https://github.com/cdeust/architect-os/gate-receipt/v1"


RECEIPT_ISSUER = "https://token.actions.githubusercontent.com"


RECEIPT_JOBS = ("gate-linux", "gate-macos")


RECEIPT_TIMEOUT_S = 60


def receipt_subject(repository, run):
    """The exact bytes the job `sign` of gate-run.yml writes for this run when both verdict jobs passed."""
    receipt = {
        "repository": repository,
        "event": run["event"],
        "head_sha": run["head_sha"],
        "run_id": run["id"],
        "run_attempt": run["run_attempt"],
        "jobs": {name: "success" for name in RECEIPT_JOBS},
    }
    return json.dumps(receipt, sort_keys=True, separators=(",", ":"))


def verify_receipt(repository, run, verify):
    """The detail of a receipt that binds this run, this attempt and this head to two green verdict jobs.

    ``verify(path, identity)`` runs `gh attestation verify` on the bytes of the receipt and returns its
    parsed JSON, or raises PostMergeError. The identity is the file of the default branch: the certificate
    of a receipt signed by a copy of gate-run.yml that a pull request holds names the reference of that
    pull request, and is refused. What is searched is the receipt of two successes: a run whose verdict
    jobs did not both pass signed other bytes, and has none.
    """
    identity = f"https://github.com/{repository}/{RECEIPT_SIGNER}@{RECEIPT_REF}"
    invocation = f"https://github.com/{repository}/actions/runs/{run['id']}/attempts/{run['run_attempt']}"
    subject = receipt_subject(repository, run)
    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp) / "gate-receipt.json"
        path.write_text(subject, encoding="utf-8")
        results = verify(str(path), identity)
    require(isinstance(results, list) and results, "no verified receipt")
    for result in results:
        verified = (
            result.get("verificationResult") if isinstance(result, dict) else None
        )
        verified = verified if isinstance(verified, dict) else {}
        statement = verified.get("statement") or {}
        certificate = (verified.get("signature") or {}).get("certificate") or {}
        if (
            statement.get("predicateType") == RECEIPT_PREDICATE
            and statement.get("predicate") == json.loads(subject)
            and certificate.get("subjectAlternativeName") == identity
            and certificate.get("runInvocationURI") == invocation
        ):
            return f"receipt of run {run['id']} attempt {run['run_attempt']} verified"
    raise PostMergeError("receipt does not bind this run, attempt and subject")


def gh_attestation_verify(path, identity, predicate_type=RECEIPT_PREDICATE):
    # source: `gh attestation verify --help` (cli.github.com/manual/gh_attestation_verify): the exact
    # certificate identity, its issuer, the predicate type, and no self-hosted runner. The type is the
    # gate's unless the caller names the review's.
    try:
        out = subprocess.run(
            [
                "gh",
                "attestation",
                "verify",
                path,
                "--repo",
                os.environ["GITHUB_REPOSITORY"],
                "--cert-identity",
                identity,
                "--cert-oidc-issuer",
                RECEIPT_ISSUER,
                "--predicate-type",
                predicate_type,
                "--deny-self-hosted-runners",
                "--format",
                "json",
            ],
            capture_output=True,
            text=True,
            timeout=RECEIPT_TIMEOUT_S,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        # Never print what the program wrote.
        raise PostMergeError("gh attestation verify did not complete") from exc
    if out.returncode < 0:
        # Ended by a signal (subprocess gives the negated number): gh gave no verdict on the receipt.
        raise PostMergeError("gh attestation verify did not complete")
    if out.returncode != 0:
        raise PostMergeError("gh attestation verify refused the receipt")
    try:
        return json.loads(out.stdout)
    except ValueError as exc:
        raise PostMergeError("gh attestation verify returned unreadable JSON") from exc


def _effective_jobs(rows, run):
    # GitHub list-jobs filter=all includes jobs retained from earlier attempts.
    # source: https://docs.github.com/en/rest/actions/workflow-jobs#list-jobs-for-a-workflow-run
    indexed, identities = {}, set()
    for job in rows:
        attempt, identity, name = job.get("run_attempt"), job.get("id"), job.get("name")
        require(
            type(attempt) is int and 0 < attempt <= run["run_attempt"],
            "invalid job attempt",
        )
        require(
            type(identity) is int and identity > 0 and identity not in identities,
            "invalid or duplicate job identity",
        )
        require(
            job.get("run_id") == run["id"] and job.get("head_sha") == run["head_sha"],
            "job source identity differs",
        )
        require(isinstance(name, str), "invalid job name")
        identities.add(identity)
        previous = indexed.get(name)
        require(
            previous is None or previous["run_attempt"] != attempt,
            "duplicate job name in one attempt",
        )
        if previous is None or attempt > previous["run_attempt"]:
            indexed[name] = job
    return list(indexed.values())


REVIEW_PATH = ".github/workflows/claude-review.yml"


REVIEW_EVENT = "workflow_run"


REVIEW_BRANCH = "main"


REVIEW_TITLE = re.compile(r"PR Review (?P<branch>\S+) (?P<head>[0-9a-f]{40})")


VERDICT_JOB = "Claude review verdict"


VERDICT_STEPS = {"Verdict approve": "approve", "Verdict block": "block"}


def _reviewed_head(run):
    """The head commit a run of the default branch's review file reviewed, or None for any other run."""
    if (
        run.get("path") != REVIEW_PATH
        or run.get("event") != REVIEW_EVENT
        or run.get("head_branch") != REVIEW_BRANCH
    ):
        return None
    title = run.get("display_title")
    match = REVIEW_TITLE.fullmatch(title) if isinstance(title, str) else None
    return match["head"] if match else None


def _pull_request(run, repository, api):
    prefix = f"/repos/{repository}"
    # PR association can be empty; accept only one exact same-repository head.
    associations = run.get("pull_requests") or []
    if not associations:
        associations = [
            pr
            for pr in api.records(f"{prefix}/commits/{run['head_sha']}/pulls")
            if pr.get("head", {}).get("sha") == run["head_sha"]
            and pr.get("head", {}).get("repo", {}).get("full_name") == repository
            and pr.get("base", {}).get("ref") == "main"
            and pr.get("base", {}).get("repo", {}).get("full_name") == repository
        ]
    require(len(associations) == 1, "source run must identify exactly one PR")
    number = associations[0].get("number")
    require(type(number) is int and number > 0, "invalid PR number")
    pr = api.request("GET", f"{prefix}/pulls/{number}")
    _pr_identity(pr, repository, run["head_sha"])
    return number, pr


def _verdict_of(run, prefix, api):
    """The verdict a review run gave: the step of its verdict job that GitHub marked in success, or None.

    GitHub writes the conclusion of a step; no account, no comment and no pull request does. A run that
    skipped the review (past the cap), whose answer was refused or whose comment could not be posted has
    neither step in success, and gives no verdict.
    """
    jobs = api.records(f"{prefix}/actions/runs/{run['id']}/jobs", "jobs")
    given = {
        VERDICT_STEPS[step.get("name")]
        for job in jobs
        if job.get("name") == VERDICT_JOB
        for step in job.get("steps") or []
        if step.get("name") in VERDICT_STEPS and step.get("conclusion") == "success"
    }
    return given.pop() if len(given) == 1 else None


VERDICT_PREDICATE = "https://github.com/cdeust/architect-os/review-verdict/v1"


VERDICT_FIELDS = (
    "codex",
    "head_sha",
    "pull_request",
    "repository",
    "run_attempt",
    "run_id",
    "severity",
    "verdict",
)


def review_subject(repository, run, head, number):
    """The exact bytes of the subject the job `attest` of claude-review.yml writes for this run."""
    return json.dumps(
        {
            "repository": repository,
            "pull_request": number,
            "head_sha": head,
            "run_id": run["id"],
            "run_attempt": run["run_attempt"],
        },
        sort_keys=True,
        separators=(",", ":"),
    )


def _count(value, top):
    return type(value) is int and 0 <= value <= top


def _verdict_of_receipt(answer, signer, where, subject):
    """The predicate of one answer of the verification when it is the receipt of this run, else None."""
    result = answer.get("verificationResult") if isinstance(answer, dict) else None
    statement = result.get("statement") if isinstance(result, dict) else None
    signature = result.get("signature") if isinstance(result, dict) else None
    certificate = signature.get("certificate") if isinstance(signature, dict) else None
    if not (isinstance(statement, dict) and isinstance(certificate, dict)):
        return None
    if (
        statement.get("predicateType") != VERDICT_PREDICATE
        or certificate.get("subjectAlternativeName") != signer
        or certificate.get("runInvocationURI") != where
    ):
        return None
    said = statement.get("predicate")
    if not isinstance(said, dict) or sorted(said) != sorted(VERDICT_FIELDS):
        return None
    if any(
        type(said[key]) is not type(value) or said[key] != value
        for key, value in subject.items()
    ):
        return None
    severity = said["severity"]
    if not (
        said["verdict"] in ("approve", "block")
        and isinstance(severity, dict)
        and sorted(severity) == ["blocker", "note"]
        # source: the shape of the answer, .github/claude-review/review.schema.json.
        and _count(severity["blocker"], 20)
        and _count(severity["note"], 3)
        and (said["verdict"] == "block" or severity["blocker"] == 0)
        and (said["codex"] is None or _count(said["codex"], 999))
    ):
        return None
    return said


def read_review_receipt(repository, run, head, number, verify):
    """The predicate of the receipt the review run signed for this pull request and head, or a failure.

    ``verify(path, identity, predicate_type)`` runs `gh attestation verify` on the bytes of the subject and
    returns its parsed JSON, or raises PostMergeError.
    """
    require(
        type(run.get("run_attempt")) is int and run["run_attempt"] > 0,
        "the review run names no attempt",
    )
    signer = f"https://github.com/{repository}/{REVIEW_PATH}@refs/heads/{REVIEW_BRANCH}"
    where = f"https://github.com/{repository}/actions/runs/{run['id']}/attempts/{run['run_attempt']}"
    subject = review_subject(repository, run, head, number)
    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp) / "review-receipt.json"
        path.write_text(subject, encoding="utf-8")
        answers = verify(str(path), signer, VERDICT_PREDICATE)
    found = [
        said
        for said in (
            _verdict_of_receipt(answer, signer, where, json.loads(subject))
            for answer in (answers if isinstance(answers, list) else [])
        )
        if said is not None
    ]
    require(
        found, "no receipt of the review binds this run, attempt, pull request and head"
    )
    return found[0]


def _pipeline_of_review(review, repository, api):
    """The successful Pipeline run of the head a completed review ran on.

    The review and the Pipeline finish in either order (ADR-1127). When the
    review ends last, its completion wakes the resolver, which then needs the
    Pipeline run of the same head: the newest one that succeeded. Without one
    the merge is held, and the Pipeline's own completion will wake the resolver.
    """
    head = _reviewed_head(review)
    require(
        head is not None
        and review.get("status") == "completed"
        and review.get("conclusion") == "success",
        "merge held: the review that woke the resolver is not a completed run of the default branch's file",
    )
    require(
        review.get("head_repository", {}).get("full_name") == repository,
        "source head repository differs",
    )
    path = f"/repos/{repository}/actions/workflows/gate.yml/runs"
    runs = [
        run
        for run in api.records(
            f"{path}?head_sha={head}&event=pull_request&status=success",
            "workflow_runs",
        )
        if run.get("head_sha") == head and type(run.get("id")) is int
    ]
    require(runs, "merge held: Pipeline has not succeeded on this head")
    return max(runs, key=lambda run: run["id"])
