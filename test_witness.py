"""Run the actual script entry points against disposable local CLI records only."""

import contextlib
from hashlib import sha256
from urllib.parse import parse_qs
import io
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import witness as w

H = "1" * 40
M = "2" * 40
S = "8" * 40


def offline(event, args):
    if event.startswith(
        ("socket.", "subprocess.", "os.system", "os.exec", "os.spawn", "os.posix_spawn")
    ):
        raise RuntimeError("The test is offline")


def page(name, rows):
    return {name: rows, "total_count": len(rows)}


class Witness(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.out = Path(d.name) / "output"
        env = dict(
            GITHUB_REPOSITORY=w.REPO,
            GITHUB_REF="refs/heads/main",
            GITHUB_SHA=M,
            GITHUB_WORKFLOW_REF=w.SOURCE,
            GITHUB_EVENT_NAME="workflow_dispatch",
            GITHUB_RUN_ID="90",
            PR="7",
            HEAD=H,
            GITHUB_OUTPUT=str(self.out),
        )
        self.enterContext(patch.dict(os.environ, env, clear=True))
        self.enterContext(patch("subprocess.run", side_effect=self.cli))
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        repo = {"full_name": w.REPO}
        self.parents = [M, H]
        self.source = {"gate": S, "review": M}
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
                repository=w.REPO,
                event="pull_request",
                head_sha=H,
                run_id=51,
                run_attempt=1,
                jobs={"gate-linux": "success", "gate-macos": "success"},
            ),
            "review": dict(
                repository=w.REPO, pull_request=7, head_sha=H, run_id=61, run_attempt=1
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
        self.change = None

    def cli(self, argv, **kw):
        self.assertEqual(argv[0], "gh")
        self.assertTrue(kw["capture_output"])
        self.assertGreater(kw["timeout"], 0)
        if argv[1:3] == ["attestation", "verify"]:
            result = self.attestation(argv)
        else:
            self.assertEqual(
                argv[:5], ["gh", "api", "--hostname", "github.com", "--method"]
            )
            method, query = argv[5:7]
            self.assertTrue(query.startswith(w.ROOT + "/"))
            path = query[len(w.ROOT) :].split("?")[0]
            self.assertEqual(method, "GET")
            self.assertEqual(argv[7:], [])
            self.queries.append(query)
            result = self.metadata(path, parse_qs(query.partition("?")[2]))
        return subprocess.CompletedProcess(argv, 0, stdout=json.dumps(result).encode())

    def metadata(self, path, params):
        if path == "/pulls/7":
            return self.pr
        if path == f"/git/commits/{S}":
            return dict(sha=S, parents=[dict(sha=x) for x in self.parents])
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
        identity = f"https://github.com/{w.REPO}/.github/workflows/{workflow}.yml@refs/heads/main"
        predicate_type = f"https://github.com/cdeust/architect-os/{kind}/v1"
        self.assertEqual(arg("--cert-identity"), identity)
        self.assertEqual(arg("--predicate-type"), predicate_type)
        self.assertEqual(arg("--repo"), w.REPO)
        self.assertEqual(
            arg("--cert-oidc-issuer"), "https://token.actions.githubusercontent.com"
        )
        self.assertIn("--deny-self-hosted-runners", args)
        cert = dict(
            sourceRepositoryDigest=self.source[name],
            sourceRepositoryURI="https://github.com/cdeust/aos-witness",
            sourceRepositoryRef="refs/pull/7/merge"
            if name == "gate"
            else "refs/heads/main",
            subjectAlternativeName=identity,
            runInvocationURI=f"https://github.com/{w.REPO}/actions/runs/{run}/attempts/{self.invocation[name]}",
        )
        statement = dict(predicateType=predicate_type, predicate=self.predicates[name])
        self.verified.append(name)
        if self.change and name == "gate":
            self.change()
        return [
            dict(
                verificationResult=dict(
                    statement=statement, signature=dict(certificate=cert)
                )
            )
        ] * self.answers[name]

    def read(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            runpy.run_path("witness.py", run_name="__main__")
        self.assertFalse(self.out.exists())
        self.assertIn("Read-only observation", buf.getvalue())
        seen = json.loads(buf.getvalue().splitlines()[-1])
        digest = seen.pop("sha256")
        self.assertEqual(
            digest,
            sha256(
                json.dumps(seen, sort_keys=True, separators=(",", ":")).encode()
            ).hexdigest(),
        )
        return seen

    def held(self):
        with self.assertRaises(SystemExit) as stopped:
            self.read()
        self.assertIsInstance(stopped.exception.__context__, w.c.PostMergeError)
        self.assertFalse(self.out.exists())

    def test_nominal_no_publication_or_output(self):
        seen = self.read()
        self.assertEqual(self.verified, ["review", "gate"] * 2)
        self.assertEqual(
            seen,
            dict(
                repository=w.REPO,
                base=M,
                head=H,
                test_merge=S,
                pr=7,
                gate=self.subjects["gate"],
                review=self.predicates["review"],
            ),
        )
        self.assertTrue(self.queries)
        self.assertFalse(any("check-runs" in q or "/merge" in q for q in self.queries))

    def test_unique_pr_association_by_commit(self):
        self.g["pull_requests"] = []
        self.assertEqual(self.read()["pr"], 7)

    def test_missing_creation_time(self):
        self.pr.pop("created_at")
        self.held()

    def test_review_older_than_pr_is_not_a_verdict(self):
        self.r["created_at"] = "2026-01-01T09:59:59Z"
        self.held()
        self.assertFalse(self.job_queries)

    def test_creation_boundary_is_inclusive(self):
        self.r["created_at"] = self.pr["created_at"]
        self.assertEqual(self.read()["review"]["run_id"], 61)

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
        seen = self.read()
        self.assertEqual((seen["gate"]["run_id"], seen["review"]["run_id"]), (51, 61))
        self.assertEqual(self.job_queries, [62, 60, 61] * 2)
        self.assertEqual(self.verified, ["review", "gate"] * 2)

    def test_latest_signed_block_cannot_be_replaced_by_earlier_approval(self):
        self.reviews.append(dict(self.r, id=60))
        self.votes[60] = dict(self.vote)
        self.vote["name"] = "Verdict block"
        self.predicates["review"]["verdict"] = "block"
        self.held()
        self.assertEqual(self.verified, ["review"])

    def test_latest_missing_signature_is_not_an_invitation_to_search(self):
        self.reviews.insert(0, dict(self.r, id=60))
        self.votes[60] = dict(self.vote)
        self.answers["review"] = 0
        self.held()
        self.assertEqual(self.verified, ["review"])

    def test_latest_gate_missing_signature_has_no_fallback(self):
        self.gates.append(dict(self.g, id=50))
        self.answers["gate"] = 0
        self.held()
        self.assertEqual(self.verified, ["review", "gate"])

    def test_old_head_and_non_main_review_do_not_count(self):
        self.reviews = [
            dict(self.r, id=62, head_branch="sample"),
            dict(self.r, id=63, display_title="PR Review sample " + "3" * 40),
        ]
        self.held()
        self.assertFalse(self.job_queries)

    def test_changed_evidence_between_reads_is_not_reported(self):
        self.change = lambda: self.predicates["review"]["severity"].update(note=2)
        self.held()
        self.assertEqual(self.verified, ["review", "gate"] * 2)

    def test_unrelated_event_never_impersonates_an_observation(self):
        os.environ["GITHUB_EVENT_NAME"] = "workflow_run"
        self.held()
        self.assertFalse(self.queries)

    def test_same_id_with_new_gate_attempt_is_not_a_stable_read(self):
        self.observed[51] = dict(self.g, run_attempt=2)
        self.held()

    def test_same_id_with_new_review_attempt_is_not_a_stable_read(self):
        self.observed[61] = dict(self.r, run_attempt=2)
        self.held()

    def test_new_verdict_during_read_prevents_reporting(self):
        self.change = lambda: self.vote.update(name="Verdict block")
        self.held()

    def test_unrelated_review_record_cannot_be_a_separate_authority(self):
        self.reviews.append(dict(self.r, id=62, event="pull_request"))
        seen = self.read()
        self.assertEqual(self.job_queries, [61, 61])
        self.assertEqual(seen["review"]["run_id"], 61)

    def test_missing_gate(self):
        self.answers["gate"] = 0
        self.held()

    def test_missing_review(self):
        self.answers["review"] = 0
        self.held()

    def test_duplicated_receipt(self):
        self.answers["review"] = 2
        self.held()

    def test_no_producers(self):
        self.gates.clear()
        self.reviews.clear()
        self.held()

    def test_duplicate_gate_run_id(self):
        self.gates.append(dict(self.g))
        self.held()

    def test_draft(self):
        self.pr["draft"] = True
        self.held()

    def test_hold(self):
        self.pr["labels"] = [{"name": "hold"}]
        self.held()

    def test_previous_merge_source(self):
        self.source["gate"] = "5" * 40
        self.held()

    def test_previous_review_source(self):
        self.source["review"] = "6" * 40
        self.held()

    def test_prior_base(self):
        self.parents[0] = "4" * 40
        self.held()

    def test_prior_head(self):
        self.parents[1] = "3" * 40
        self.held()

    def test_pending_synthesis(self):
        self.pr["merge_commit_sha"] = None
        self.held()

    def test_changed_synthesis(self):
        self.change = lambda: self.pr.update(merge_commit_sha="3" * 40)
        self.held()

    def test_new_head(self):
        self.change = lambda: self.pr["head"].update(sha="3" * 40)
        self.held()

    def test_new_review(self):
        self.change = lambda: self.r.update(conclusion="failure")
        self.held()

    def test_new_main(self):
        self.pr["base"]["sha"] = "4" * 40
        self.held()

    def test_attempt_changed_during_verification(self):
        self.change = lambda: (
            self.g.update(run_attempt=2),
            self.subjects["gate"].update(run_attempt=2),
        )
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

    def test_duplicate_review_is_not_selected(self):
        self.reviews.append(dict(self.r))
        self.held()

    def test_invalid_attempt_is_not_a_number(self):
        self.r["run_attempt"] = True
        self.held()

    def test_dispatch_must_match_current_sha(self):
        os.environ["HEAD"] = "6" * 40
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

    def test_no_publication_path_in_the_observer(self):
        root = Path(__file__).parent
        text = (root / ".github/workflows/verdict.yml").read_text()
        self.assertNotIn(": write", text)
        self.assertNotIn("secrets.", text)
        self.assertNotIn("environment:", text)
        self.assertNotIn("create-github-app-token", text)
        self.assertNotIn("outputs:", text)
        self.assertFalse((root / "publish.py").exists())
        self.assertNotIn("publish.py", text)
        self.assertNotIn("workflow_run:", text)
        self.assertIn("workflow_dispatch:", text)
        self.assertIn("python3 -B -E -s witness.py", text)
        self.assertIn("ref: ${{ github.sha }}", text)


if __name__ == "__main__":
    sys.addaudithook(offline)
    unittest.main(verbosity=2)
