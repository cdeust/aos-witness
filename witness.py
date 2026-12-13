"""Read-only evidence replay. No workflow_run event, check, merge or authority."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass

import receipts as c
from receipts import REVIEW_BRANCH, REVIEW_EVENT, _reviewed_head, _verdict_of, require

REPO = "cdeust/aos-witness"
ROOT = "/repos/" + REPO
SOURCE = REPO + "/.github/workflows/verdict.yml@refs/heads/main"


def number(value):
    c.require(
        isinstance(value, str) and re.fullmatch(r"[1-9][0-9]{0,18}", value),
        "Expected a positive decimal id",
    )
    return int(value)


def integer(value):
    c.require(type(value) is int and value > 0, "Invalid GitHub identifier")
    return value


class Reader:
    """Fixed origin, GET only. Never log response bodies or CLI diagnostics."""

    def request(self, method, path):
        c.require(
            method == "GET" and path.startswith(ROOT + "/"), "Read outside the witness"
        )
        result = subprocess.run(
            ["gh", "api", "--hostname", "github.com", "--method", "GET", path],
            capture_output=True,
            timeout=60,
            check=False,
        )
        c.require(result.returncode == 0, "GitHub metadata unavailable")
        return json.loads(result.stdout)

    def records(self, path, key=None):
        # A filtered Actions search can stop at 1,000. Never accept a partial set.
        sep = "&" if "?" in path else "?"
        found = []
        total = None
        for page in range(1, 11):
            data = self.request("GET", f"{path}{sep}per_page=100&page={page}")
            if key:
                count = data["total_count"]
                c.require(
                    type(count) is int
                    and 0 <= count < 1000
                    and (total is None or total == count),
                    "Incomplete or changing GitHub result set",
                )
                total = count
            rows = data[key] if key else data
            c.require(
                isinstance(rows, list) and len(rows) <= 100, "Invalid GitHub page"
            )
            found.extend(rows)
            if len(rows) < 100:
                c.require(total is None or total == len(found), "Missing rows")
                if key == "workflow_runs":
                    ids = [integer(row["id"]) for row in found]
                    c.require(len(set(ids)) == len(ids), "Duplicate workflow run")
                return found
        raise c.PostMergeError("Unbounded GitHub result set")


@dataclass(frozen=True)
class Target:
    pr: int
    head: str
    main: str

    @classmethod
    def from_env(cls):
        c.require(
            os.environ["GITHUB_REPOSITORY"] == REPO
            and os.environ["GITHUB_EVENT_NAME"] == "workflow_dispatch"
            and os.environ["GITHUB_REF"] == "refs/heads/main"
            and os.environ["GITHUB_WORKFLOW_REF"] == SOURCE,
            "Only the witness workflow dispatched on main may proceed",
        )
        return cls(
            number(os.environ["PR"]),
            c.full_sha(os.environ["HEAD"]),
            c.full_sha(os.environ["GITHUB_SHA"]),
        )


def current(api, t):
    pr = api.request("GET", f"{ROOT}/pulls/{t.pr}")
    c._pr_identity(pr, REPO, t.head)
    c.require(
        integer(pr["number"]) == t.pr
        and pr["base"]["sha"] == t.main
        and pr["state"] == "open"
        and pr["draft"] is False
        and pr["merged"] is False,
        "PR is not current and eligible",
    )
    c.require(
        "do not merge" not in pr["title"].lower()
        and not any(
            x["name"].lower() in ("hold", "do-not-merge") for x in pr["labels"]
        ),
        "PR is on hold",
    )
    return pr


def observed_review(api, t, pr, verify):
    """Use main's verdict selection unchanged, binding its reader to this witness.

    Only the review selected by the resolver reaches the reader. A failed
    signature is terminal, never a request to find a different review.
    """
    evidence = []

    def _review_receipt(repository, run, head, number, verdict):
        c.require(
            run.get("head_sha") == t.main and run.get("status") == "completed",
            "The review is not from this main revision",
        )
        signed = c.read_review_receipt(repository, run, head, number, verify)
        c.require(signed["verdict"] == verdict, "Signed verdict and job disagree")
        evidence.append((run, signed))

    # AST-identical selector from pipeline-after-merge.yml. verify_origin.py
    # checks its AST against the pinned source alongside receipts.py.
    # Keep even the original docstring's trailing indentation when nested.
    def _review_approves(pr, head, repository, api):
        "The Claude review of this exact head decides the merge (ADR-1121).\n\n    A verdict counts only when it is that of a run of the default branch's claude-review.yml whose title\n    names this head. A review of an older head names another commit, and a run of a pull request's own\n    copy of the workflow has another event, so neither can approve this head. The latest verdict wins, and\n    the receipt that run signed is verified (`_review_receipt`).\n\x20\x20\x20\x20"
        prefix = f"/repos/{repository}"
        since = pr.get("created_at")
        require(
            isinstance(since, str) and re.fullmatch(r"[0-9TZ:-]+", since),
            "invalid PR creation date",
        )
        runs = [
            run
            for run in api.records(
                f"{prefix}/actions/workflows/claude-review.yml/runs"
                f"?event={REVIEW_EVENT}&branch={REVIEW_BRANCH}&created=%3E%3D{since}",
                "workflow_runs",
            )
            if _reviewed_head(run) == head
            and run.get("conclusion") == "success"
            and type(run.get("id")) is int
        ]
        require(runs, "merge held: no Claude review ran on this head")
        verdicts = [
            (run["id"], verdict)
            for run in runs
            for verdict in [_verdict_of(run, prefix, api)]
            if verdict is not None
        ]
        require(verdicts, "merge held: Claude has given no verdict on this head")
        latest, verdict = max(verdicts)
        _review_receipt(
            repository,
            next(run for run in runs if run["id"] == latest),
            head,
            pr.get("number"),
            verdict,
        )
        require(verdict == "approve", "merge held: Claude review verdict is block")

    _review_approves(pr, t.head, REPO, api)
    c.require(len(evidence) == 1, "Expected the selected review receipt")
    return evidence[0]


def confirmed(api, selected):
    """Re-read GitHub's selected run and its attempt. There is no event to trust."""
    run_id = integer(selected["id"])
    run = api.request("GET", f"{ROOT}/actions/runs/{run_id}")
    for source in (selected, run):
        c.require(
            source["repository"]["full_name"] == REPO
            and source["head_repository"]["full_name"] == REPO,
            "Run belongs to another repository",
        )
        integer(source["id"])
        integer(source["run_attempt"])
    c.require(
        all(
            run.get(k) == selected.get(k)
            for k in (
                "id",
                "run_attempt",
                "head_sha",
                "head_branch",
                "path",
                "event",
                "status",
                "conclusion",
                "display_title",
            )
        ),
        "Selected run changed",
    )
    return run


def verify_one(path, identity, kind=c.RECEIPT_PREDICATE):
    result = c.gh_attestation_verify(path, identity, kind)
    c.require(
        isinstance(result, list) and len(result) == 1,
        "Missing or ambiguous verified receipt",
    )
    return result


def certified_sources(t, synthesis):
    """Match the signed source, separate from the signing workflow's identity.

    Fulcio: github/principal.go binds repository, sha, ref as
    sourceRepositoryURI, sourceRepositoryDigest, sourceRepositoryRef.
    """

    def verified(path, identity, kind=c.RECEIPT_PREDICATE):
        answers = verify_one(path, identity, kind)
        cert = answers[0]["verificationResult"]["signature"]["certificate"]
        source, ref = (
            (synthesis, f"refs/pull/{t.pr}/merge")
            if kind == c.RECEIPT_PREDICATE
            else (t.main, "refs/heads/main")
        )
        c.require(
            cert.get("sourceRepositoryURI") == f"https://github.com/{REPO}"
            and cert.get("sourceRepositoryDigest") == source
            and cert.get("sourceRepositoryRef") == ref,
            "Attestation is not for the expected source revision",
        )
        return answers

    return verified


def evidence(api, t):
    pr = current(api, t)
    # The v1 gate subject signs the PR head, not the tested base. The signed
    # source commit of the pull_request run must be the current test merge.
    synthesis = c.full_sha(pr.get("merge_commit_sha"))
    merge = api.request("GET", f"{ROOT}/git/commits/{synthesis}")
    c.require(
        merge["sha"] == synthesis
        and [p["sha"] for p in merge["parents"]] == [t.main, t.head],
        "Test merge parents differ",
    )
    verify = certified_sources(t, synthesis)
    review, signed = observed_review(api, t, pr, verify)
    review = confirmed(api, review)
    # This is the selector of the review-completed branch, not its event.
    # No workflow_run is synthesized and the effectful resolver is absent.
    gate = confirmed(api, c._pipeline_of_review(review, REPO, api))
    c._validate_run(gate, REPO)
    c.require(gate["id"] != review["id"], "Distinct producers required")
    n, associated = c._pull_request(gate, REPO, api)
    c.require(
        n == t.pr
        and associated["number"] == n
        and gate["head_branch"] == pr["head"]["ref"],
        "Gate is not for this PR",
    )
    jobs = api.records(f"{ROOT}/actions/runs/{gate['id']}/jobs?filter=all", "jobs")
    c._validate_jobs(c._effective_jobs(jobs, gate))
    c.verify_receipt(REPO, gate, verify)
    c.require(
        current(api, t).get("merge_commit_sha") == synthesis, "Test merge changed"
    )
    return {
        "repository": REPO,
        "test_merge": synthesis,
        "base": t.main,
        "head": t.head,
        "pr": t.pr,
        "gate": json.loads(c.receipt_subject(REPO, gate)),
        "review": signed,
    }


def main():
    api, target = Reader(), Target.from_env()
    # Read twice, including the two selectors and signatures. Nothing here
    # sets a job output, creates a check, makes a merge or authorizes one.
    seen = evidence(api, target)
    require(seen == evidence(api, target), "Evidence changed during observation")
    digest = hashlib.sha256(
        json.dumps(seen, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    print("Read-only observation, not a check or authorization:")
    print(json.dumps({**seen, "sha256": digest}, sort_keys=True))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        sys.exit(
            "No observation: the selected evidence is missing, changed, blocked or unverified."
        )
