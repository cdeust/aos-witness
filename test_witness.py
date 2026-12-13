"""Offline compatibility against the pinned Architect OS resolver, never a runtime consumer."""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs

import test_producers as producer
from review_decision import REPO
from verify_origin import DIGEST, PATH, check, pinned

ROOT = "/repos/" + REPO

H = "1" * 40
M = "2" * 40
S = "8" * 40


class Boundary(Exception):
    """Stop when the real resolver reaches the exact merge request. No write."""


def code(source):
    check(source)
    raw = pinned(source, PATH, DIGEST)
    body = raw.decode().split("<<'PY'\n", 1)[1].split("\n          PY", 1)[0]
    return compile(textwrap.dedent(body), PATH, "exec")


def page(name, rows):
    return {name: rows, "total_count": len(rows)}


class Witness(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.out = Path(d.name) / "output"
        env = dict(
            GITHUB_REPOSITORY=REPO,
            GITHUB_REF="refs/heads/main",
            GITHUB_SHA=M,
            GITHUB_EVENT_NAME="workflow_run",
            GITHUB_RUN_ID="90",
            PR="7",
            HEAD=H,
            GITHUB_OUTPUT=str(self.out),
        )
        self.enterContext(patch.dict(os.environ, env, clear=True))
        self.enterContext(patch("subprocess.run", side_effect=self.cli))
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        repo = {"full_name": REPO}
        self.invocation = {"gate": 1, "review": 1}
        self.pr = dict(
            merge_commit_sha=S,
            created_at="2026-01-01T10:00:00Z",
            number=7,
            state="open",
            title="Nominal",
            draft=False,
            merged=False,
            labels=[],
            head=dict(repo=repo, sha=H, ref="sample"),
            base=dict(repo=repo, ref="main", sha=M),
        )
        common = dict(
            repository=repo,
            head_repository=repo,
            status="completed",
            conclusion="success",
            created_at="2026-01-01T10:00:01Z",
            run_attempt=1,
        )
        self.g = dict(
            common,
            id=51,
            event="pull_request",
            name="gate",
            path=".github/workflows/gate.yml",
            head_branch="sample",
            head_sha=H,
            pull_requests=[{"number": 7}],
        )
        self.r = dict(
            common,
            id=61,
            event="workflow_run",
            path=".github/workflows/claude-review.yml",
            head_branch="main",
            head_sha=M,
            display_title="PR Review sample " + H,
        )
        self.gates = [self.g]
        self.reviews = [self.r]
        self.gate_jobs = [
            dict(
                id=i,
                run_id=51,
                head_sha=H,
                run_attempt=1,
                name=n,
                status="completed",
                conclusion="success",
            )
            for i, n in enumerate(("gate-linux", "gate-macos"), 1)
        ]
        self.vote = {"name": "Verdict approve", "conclusion": "success"}
        self.subjects = {
            "gate": dict(
                repository=REPO,
                event="pull_request",
                head_sha=H,
                run_id=51,
                run_attempt=1,
                jobs={"gate-linux": "success", "gate-macos": "success"},
            ),
            "review": dict(
                repository=REPO, pull_request=7, head_sha=H, run_id=61, run_attempt=1
            ),
        }
        self.predicates = {
            "gate": dict(self.subjects["gate"]),
            "review": dict(
                self.subjects["review"],
                verdict="approve",
                codex=None,
                severity=dict(blocker=0, note=1),
            ),
        }
        self.answers = {"gate": 1, "review": 1}
        self.queries = []
        self.votes = {61: self.vote}
        self.job_queries = []
        self.observed = {}
        self.verified = []
        self.ns = {"__name__": "resolver_scenario"}
        exec(RESOLVER, self.ns)
        self.ns.update(RECEIPT_ENFORCED=True, VERDICT_ENFORCED=True)
        self.wake = self.r

    def cli(self, argv, **kw):
        self.assertEqual(argv[0], "gh")
        self.assertTrue(kw["capture_output"])
        self.assertGreater(kw["timeout"], 0)
        self.assertEqual(argv[1:3], ["attestation", "verify"])
        result = self.attestation(argv)
        return subprocess.CompletedProcess(argv, 0, stdout=json.dumps(result))

    def metadata(self, path, params):
        if path == "/pulls/7":
            return self.pr
        if path == "/actions/workflows/gate.yml/runs":
            self.assertEqual(params["head_sha"], [H])
            self.assertEqual(params["event"], ["pull_request"])
            self.assertEqual(params["status"], ["success"])
            return page(
                "workflow_runs", [g for g in self.gates if g["conclusion"] == "success"]
            )
        if path == "/actions/workflows/claude-review.yml/runs":
            self.assertEqual(params["created"], [">=" + self.pr["created_at"]])
            self.assertEqual(params["event"], ["workflow_run"])
            self.assertEqual(params["branch"], ["main"])
            rows = [r for r in self.reviews if r["created_at"] >= self.pr["created_at"]]
            start = (int(params["page"][0]) - 1) * 100
            return dict(workflow_runs=rows[start : start + 100], total_count=len(rows))
        if path == f"/commits/{H}/pulls":
            return [self.pr]
        for run in self.gates + self.reviews:
            if path == f"/actions/runs/{run['id']}":
                return self.observed.get(run["id"], run)
        if path == "/actions/runs/51/jobs":
            self.assertEqual(params["filter"], ["all"])
            return page("jobs", self.gate_jobs)
        for rid, vote in self.votes.items():
            if path == f"/actions/runs/{rid}/jobs":
                self.job_queries.append(rid)
                return page(
                    "jobs", [{"name": "Claude review verdict", "steps": [vote]}]
                )
        self.fail(f"Unexpected endpoint: {path}")

    def attestation(self, args):
        def arg(name):
            return args[args.index(name) + 1]

        subject = Path(args[3])
        name = {"gate-receipt.json": "gate", "review-receipt.json": "review"}[
            subject.name
        ]
        self.assertEqual(
            subject.read_bytes(),
            json.dumps(
                self.subjects[name], sort_keys=True, separators=(",", ":")
            ).encode(),
        )
        workflow, kind, run = (
            ("gate-run", "gate-receipt", 51)
            if name == "gate"
            else ("claude-review", "review-verdict", 61)
        )
        identity = f"https://github.com/{REPO}/.github/workflows/{workflow}.yml@refs/heads/main"
        predicate_type = f"https://github.com/cdeust/architect-os/{kind}/v1"
        self.assertEqual(arg("--cert-identity"), identity)
        self.assertEqual(arg("--predicate-type"), predicate_type)
        self.assertEqual(arg("--repo"), REPO)
        self.assertEqual(
            arg("--cert-oidc-issuer"), "https://token.actions.githubusercontent.com"
        )
        self.assertIn("--deny-self-hosted-runners", args)
        cert = dict(
            subjectAlternativeName=identity,
            runInvocationURI=f"https://github.com/{REPO}/actions/runs/{run}/attempts/{self.invocation[name]}",
        )
        statement = dict(predicateType=predicate_type, predicate=self.predicates[name])
        self.verified.append(name)
        return [
            dict(
                verificationResult=dict(
                    statement=statement, signature=dict(certificate=cert)
                )
            )
        ] * self.answers[name]

    def read(self):
        # Both selectors, both receipt readers, pagination, and the decision are
        # executed from the one pinned, unmodified workflow body. Simulate only
        # GitHub records and the command's returned attestations.
        case = self

        class Local:
            records = case.ns["GitHub"].records

            def request(self, method, query, body=None):
                if method == "PUT":
                    case.assertEqual(query, ROOT + "/pulls/7/merge")
                    case.assertEqual(body, {"sha": H, "merge_method": "squash"})
                    raise Boundary()
                case.assertEqual(method, "GET")
                case.assertTrue(query.startswith(ROOT + "/"))
                case.queries.append(query)
                return case.metadata(
                    query[len(ROOT) :].split("?")[0], parse_qs(query.partition("?")[2])
                )

        event = {"repository": {"full_name": REPO}, "workflow_run": self.wake}
        self.ns["resolve"](event, REPO, Local())
        self.fail("resolver returned past the test boundary")

    def reaches_boundary(self):
        with self.assertRaises(Boundary):
            self.read()
        self.assertFalse(self.out.exists())

    def held(self):
        with self.assertRaises(self.ns["PostMergeError"]):
            self.read()
        self.assertFalse(self.out.exists())

    def test_exact_writer_bytes_for_both_wakes(self):
        p = producer.Producers()
        self.addCleanup(p.doCleanups)
        p.setUp()
        p.gate_attempt = 2
        p.env["GITHUB_RUN_ATTEMPT"] = "3"
        p.pair()
        self.subjects, self.predicates = p.subjects, p.predicates
        self.g["run_attempt"] = 2
        self.r["run_attempt"] = 3
        self.invocation = {"gate": 2, "review": 3}
        for job in self.gate_jobs:
            job["run_attempt"] = 2
        for event in (self.g, self.r):
            self.wake = event
            self.reaches_boundary()
        self.assertEqual(self.verified, ["gate", "review"] * 2)

    def test_observation_is_separate(self):
        self.ns.update(RECEIPT_ENFORCED=False, VERDICT_ENFORCED=False)
        self.answers = {"gate": 0, "review": 0}
        self.reaches_boundary()
        self.assertEqual(self.verified, ["gate", "review"])

    def test_unique_pr_association_by_commit(self):
        self.g["pull_requests"] = []
        self.reaches_boundary()

    def test_missing_creation_time(self):
        self.pr.pop("created_at")
        self.held()

    def test_review_older_than_pr_is_not_a_verdict(self):
        self.r["created_at"] = "2026-01-01T09:59:59Z"
        self.held()
        self.assertFalse(self.job_queries)

    def test_creation_boundary_is_inclusive(self):
        self.r["created_at"] = self.pr["created_at"]
        self.reaches_boundary()

    def test_latest_decisive_review_across_pages_and_newest_successful_gate(self):
        ignored = "PR Review sample " + "3" * 40
        self.reviews = [
            dict(self.r, id=i, display_title=ignored) for i in range(1000, 1098)
        ]
        self.reviews.extend([dict(self.r, id=62), dict(self.r, id=60), self.r])
        self.votes.update(
            {
                60: dict(self.vote, name="Verdict block"),
                62: dict(self.vote, conclusion="skipped"),
            }
        )
        self.gates = [
            dict(self.g, id=50),
            dict(self.g, id=52, conclusion="failure"),
            self.g,
        ]
        self.reaches_boundary()
        self.assertEqual(self.job_queries, [62, 60, 61])
        self.assertEqual(self.verified, ["gate", "review"])

    def test_latest_signed_block_cannot_be_replaced_by_earlier_approval(self):
        self.reviews.append(dict(self.r, id=60))
        self.votes[60] = dict(self.vote)
        self.vote["name"] = "Verdict block"
        self.predicates["review"]["verdict"] = "block"
        self.held()
        self.assertEqual(self.verified, ["gate", "review"])

    def test_latest_missing_signature_is_not_an_invitation_to_search(self):
        self.reviews.insert(0, dict(self.r, id=60))
        self.votes[60] = dict(self.vote)
        self.answers["review"] = 0
        self.held()
        self.assertEqual(self.verified, ["gate", "review"])

    def test_latest_gate_missing_signature_has_no_fallback(self):
        self.gates.append(dict(self.g, id=50))
        self.answers["gate"] = 0
        self.held()
        self.assertEqual(self.verified, ["gate"])

    def test_old_head_and_non_main_review_do_not_count(self):
        self.wake = self.g
        self.reviews = [
            dict(self.r, id=62, head_branch="sample"),
            dict(self.r, id=63, display_title="PR Review sample " + "3" * 40),
        ]
        self.held()
        self.assertFalse(self.job_queries)

    def test_same_id_with_new_gate_attempt_is_not_a_stable_read(self):
        self.observed[51] = dict(self.g, run_attempt=2)
        self.held()

    def test_unrelated_review_record_cannot_be_a_separate_authority(self):
        self.reviews.append(dict(self.r, id=62, event="pull_request"))
        self.reaches_boundary()
        self.assertEqual(self.job_queries, [61])

    def test_missing_gate(self):
        self.answers["gate"] = 0
        self.held()

    def test_missing_review(self):
        self.answers["review"] = 0
        self.held()

    def test_review_wakes_without_gate(self):
        self.gates.clear()
        self.held()

    def test_draft(self):
        self.pr["draft"] = True
        self.held()

    def test_hold(self):
        self.pr["labels"] = [{"name": "hold"}]
        self.held()

    def test_stale_review_invocation(self):
        self.r["run_attempt"] = 2
        self.subjects["review"]["run_attempt"] = 2
        self.predicates["review"]["run_attempt"] = 2
        self.held()

    def test_stale_gate_invocation(self):
        self.g["run_attempt"] = 2
        self.subjects["gate"]["run_attempt"] = 2
        self.predicates["gate"]["run_attempt"] = 2
        self.held()

    def test_stale_signed_tally(self):
        self.r["run_attempt"] = 2
        self.invocation["review"] = 2
        self.subjects["review"]["run_attempt"] = 2
        self.held()

    def test_invalid_attempt_is_not_a_number(self):
        self.r["run_attempt"] = True
        self.held()

    def test_other_pr(self):
        self.predicates["review"]["pull_request"] = 8
        self.held()

    def test_other_receipt(self):
        self.predicates["gate"]["head_sha"] = "3" * 40
        self.held()

    def test_no_review_vote(self):
        self.vote["conclusion"] = "skipped"
        self.held()

    def test_signed_block(self):
        self.predicates["review"]["verdict"] = "block"
        self.held()

    def test_unfinished_gate(self):
        self.gate_jobs[0]["conclusion"] = "skipped"
        self.held()

    def test_new_head(self):
        self.pr["head"]["sha"] = "4" * 40
        self.held()

    def test_gate_wakes_without_review(self):
        self.wake = self.g
        self.reviews.clear()
        self.held()
        self.assertEqual(self.verified, ["gate"])

    def test_export_matches_trusted_checkout(self):
        check(SOURCE)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("test_witness.py AOS_CHECKOUT")
    SOURCE = Path(sys.argv.pop())
    sys.addaudithook(producer.offline)
    RESOLVER = code(SOURCE)
    unittest.main(verbosity=2)
