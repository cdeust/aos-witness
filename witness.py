"""One-shot witness. No dispatch input can supply a decision or a receipt."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from dataclasses import dataclass

import receipts as c

REPO = "cdeust/aos-witness"
ROOT = "/repos/" + REPO
SOURCE = REPO + "/.github/workflows/verdict.yml@refs/heads/main"
CHECK = "aos-verdict"
APP = "aos-verdict-cdeust"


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


def source_runs(api, t):
    path = ROOT + "/actions/workflows/"
    gates = api.records(
        path + "gate.yml/runs?event=pull_request&head_sha=" + t.head, "workflow_runs"
    )
    reviews = [
        r
        for r in api.records(
            path + "claude-review.yml/runs?event=workflow_run&branch=main",
            "workflow_runs",
        )
        if c._reviewed_head(r) == t.head
    ]
    c.require(
        len(gates) == len(reviews) == 1,
        "Need one gate and one review on a fresh witness head",
    )
    gate, review = gates[0], reviews[0]
    c._validate_run(gate, REPO)
    c.require(
        gate["head_sha"] == t.head
        and review["head_sha"] == t.main
        and review["status"] == "completed"
        and review["conclusion"] == "success",
        "Expected completed runs on this head and main",
    )
    for run in (gate, review):
        c.require(
            run["repository"]["full_name"] == REPO
            and run["head_repository"]["full_name"] == REPO,
            "Run belongs to another repository",
        )
        integer(run["id"])
        # The canonical readers bind each current attempt in the signed subject
        # and the certificate invocation; a previous attempt is not evidence.
        integer(run["run_attempt"])
    c.require(gate["id"] != review["id"], "Distinct producers required")
    return gate, review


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


def assess(api, t):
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
    gate, review = source_runs(api, t)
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
    signed = c.read_review_receipt(REPO, review, t.head, t.pr, verify)
    c.require(
        c._verdict_of(review, ROOT, api) == signed["verdict"] == "approve",
        "No concordant signed approval",
    )
    # Repeat the selection after signature verification, before releasing the binding.
    c.require(
        ids(source_runs(api, t)) == ids((gate, review)),
        "Runs changed during verification",
    )
    c.require(
        current(api, t).get("merge_commit_sha") == synthesis, "Test merge changed"
    )
    claim = {
        "repository": REPO,
        "test_merge": synthesis,
        "base": t.main,
        "head": t.head,
        "pr": t.pr,
        "gate": json.loads(c.receipt_subject(REPO, gate)),
        "review": signed,
    }
    return hashlib.sha256(
        json.dumps(claim, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def ids(runs):
    return [(r["id"], r["run_attempt"]) for r in runs]


def main():
    binding = assess(Reader(), Target.from_env())
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as output:
        print("binding=" + binding, file=output)
    print("Both receipts verified for the same witness PR and head; binding " + binding)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        sys.exit(
            "No witness decision: required metadata or signed evidence failed verification."
        )
