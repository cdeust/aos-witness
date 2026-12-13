"""Run the actual script entry points against disposable local CLI records only."""

import contextlib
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
            APP_ID="110",
            APP_SLUG=w.APP,
            INSTALLATION="230",
            EXPECTED_INSTALLATION="230",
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
        self.posts = []
        self.remote = []
        self.verified = []
        self.readback = None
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
            if method == "POST":
                self.assertEqual((path, argv[7:]), ("/check-runs", ["--input", "-"]))
                payload = json.loads(kw["input"])
                self.posts.append(payload)
                result = dict(payload, id=88, app={"id": 110, "slug": w.APP})
                self.remote.append(result)
            else:
                self.assertEqual(method, "GET")
                result = self.metadata(path)
        return subprocess.CompletedProcess(argv, 0, stdout=json.dumps(result).encode())

    def metadata(self, path):
        if path == "/pulls/7":
            return self.pr
        if path == f"/git/commits/{S}":
            return dict(sha=S, parents=[dict(sha=x) for x in self.parents])
        if path == "/actions/workflows/gate.yml/runs":
            return page("workflow_runs", self.gates)
        if path == "/actions/workflows/claude-review.yml/runs":
            return page("workflow_runs", self.reviews)
        if path == "/actions/runs/51/jobs":
            return page("jobs", self.gate_jobs)
        if path == "/actions/runs/61/jobs":
            return page(
                "jobs", [{"name": "Claude review verdict", "steps": [self.vote]}]
            )
        if path == f"/commits/{H}/check-runs":
            return page("check_runs", self.remote)
        if path == "/check-runs/88":
            return self.readback or self.remote[0]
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
        if self.change and name == "review":
            self.change()
        return [
            dict(
                verificationResult=dict(
                    statement=statement, signature=dict(certificate=cert)
                )
            )
        ] * self.answers[name]

    def read(self):
        runpy.run_path("witness.py", run_name="__main__")
        return self.out.read_text().splitlines()[-1].removeprefix("binding=")

    def publish(self):
        runpy.run_path("publish.py", run_name="__main__")

    def decide(self):
        os.environ["BINDING"] = self.read()
        os.environ["RECONFIRMED"] = self.read()

    def held(self):
        with self.assertRaises(SystemExit) as stopped:
            self.read()
        self.assertIsInstance(stopped.exception.__context__, w.c.PostMergeError)
        self.assertFalse(self.out.exists())
        self.assertFalse(self.posts)

    def test_nominal_once_and_repeat(self):
        self.decide()
        self.assertEqual(self.verified, ["gate", "review"] * 2)
        self.publish()
        self.publish()
        self.assertEqual(len(self.posts), 1)
        post = self.posts[0]
        self.assertEqual(
            (post["name"], post["head_sha"], post["conclusion"]),
            (w.CHECK, H, "success"),
        )
        self.assertEqual(post["external_id"], os.environ["BINDING"])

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

    def test_second_run(self):
        self.gates.append(dict(self.g, id=53))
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
        self.change = lambda: self.r.update(id=65)
        self.held()

    def test_new_main(self):
        self.pr["base"]["sha"] = "4" * 40
        self.held()

    def test_attempt_changed_during_verification(self):
        self.change = lambda: self.r.update(run_attempt=2)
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
        self.reviews.append(dict(self.r, id=62))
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

    def test_other_app(self):
        self.decide()
        os.environ["APP_SLUG"] = "unassigned"
        with self.assertRaises(SystemExit) as stopped:
            self.publish()
        self.assertIsInstance(stopped.exception.__context__, w.c.PostMergeError)
        self.assertFalse(self.posts)

    def test_other_installation(self):
        self.decide()
        os.environ["INSTALLATION"] = "240"
        with self.assertRaises(SystemExit) as stopped:
            self.publish()
        self.assertIsInstance(stopped.exception.__context__, w.c.PostMergeError)
        self.assertFalse(self.posts)

    def test_disagreeing_binding(self):
        os.environ["BINDING"] = self.read()
        self.predicates["review"]["severity"]["note"] = 2
        os.environ["RECONFIRMED"] = self.read()
        with self.assertRaises(SystemExit) as stopped:
            self.publish()
        self.assertIsInstance(stopped.exception.__context__, w.c.PostMergeError)
        self.assertFalse(self.posts)

    def test_ambiguous_delivery(self):
        self.decide()
        self.readback = {"name": "another"}
        with self.assertRaises(SystemExit) as stopped:
            self.publish()
        self.assertIsInstance(stopped.exception.__context__, w.c.PostMergeError)
        self.assertEqual(len(self.posts), 1)


if __name__ == "__main__":
    sys.addaudithook(offline)
    unittest.main(verbosity=2)
