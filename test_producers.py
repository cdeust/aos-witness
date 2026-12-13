"""Exercise the actual receipt writers and decisions offline on disposable data."""

import contextlib
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import unittest
from unittest.mock import patch

import test_witness as tw
from verify_origin import writer

ROOT = Path(__file__).parent.resolve()
WORKFLOWS = ROOT / ".github/workflows"


class Producers(unittest.TestCase):
    def setUp(self):
        # Reuse the consumer's no-network entry points and metadata, not its claims.
        self.f = tw.Witness()
        self.addCleanup(self.f.doCleanups)
        self.f.setUp()
        self.temp = self.f.out.parent
        self.answer = dict(
            verdict="approve", summary="Read sample", blockers=[], notes=["One"]
        )
        self.env = dict(
            PR="7",
            HEAD_SHA=tw.H,
            ENABLED="true",
            GITHUB_SHA=tw.M,
            GITHUB_REF="refs/heads/main",
            GITHUB_RUN_ATTEMPT="1",
            GITHUB_EVENT_NAME="workflow_run",
            GITHUB_RUN_ID="61",
            GITHUB_SERVER_URL="https://github.com",
            GITHUB_WORKFLOW_REF=tw.w.REPO
            + "/.github/workflows/claude-review.yml@refs/heads/main",
            INPUT_COMPLETE="true",
            INPUT_CUT="",
            INPUT_REFUSED="false",
            GITHUB_OUTPUT=str(self.temp / "review-output"),
        )

    def decision(self, command="decide"):
        def api(args, **kw):
            if args[2:4] == ["--paginate", "--slurp"]:
                self.assertEqual(
                    args[4], "repos/cdeust/aos-witness/pulls/7/reviews?per_page=100"
                )
                return subprocess.CompletedProcess(args, 0, stdout="[[]]")
            return self.f.cli(args, **kw)

        with (
            patch.dict(os.environ, self.env, REVIEW=json.dumps(self.answer)),
            patch.object(sys, "argv", ["review_decision.py", command]),
            patch("subprocess.run", side_effect=api),
        ):
            runpy.run_path("review_decision.py", run_name="__main__")
        if command == "current":
            self.assertFalse(Path(self.env["GITHUB_OUTPUT"]).exists())
            return
        return dict(
            x.split("=", 1)
            for x in Path(self.env["GITHUB_OUTPUT"]).read_text().splitlines()
        )

    def receipt(self, workflow, args, env):
        source = writer((WORKFLOWS / workflow).read_text())
        with (
            patch.dict(os.environ, env, clear=True),
            patch.object(sys, "argv", ["-", *args]),
        ):
            # These are the checked-in Python writer blocks, not reviewer output.
            exec(compile(source, workflow, "exec"), {"__name__": "__main__"})

    def pair(self, linux="success", macos="success"):
        gate = self.temp / "gate-receipt.json"
        self.receipt(
            "gate-run.yml",
            [str(gate)],
            dict(
                GITHUB_REPOSITORY=tw.w.REPO,
                GITHUB_EVENT_NAME="pull_request",
                GITHUB_SHA=tw.S,
                PULL_REQUEST_HEAD=tw.H,
                GITHUB_RUN_ID="51",
                GITHUB_RUN_ATTEMPT=str(self.f.g["run_attempt"]),
                LINUX_RESULT=linux,
                MACOS_RESULT=macos,
            ),
        )
        self.decision("current")
        fields = self.decision()
        self.receipt(
            "claude-review.yml",
            [str(self.temp)],
            dict(
                GITHUB_REPOSITORY=tw.w.REPO,
                GITHUB_RUN_ID="61",
                GITHUB_RUN_ATTEMPT=self.env["GITHUB_RUN_ATTEMPT"],
                PR="7",
                HEAD_SHA=tw.H,
                **{k.upper(): v for k, v in fields.items()},
            ),
        )
        out = self.temp / "review-receipt.json"
        self.f.subjects = {
            "gate": json.loads(gate.read_bytes()),
            "review": json.loads(out.read_bytes()),
        }
        self.f.predicates = {
            "gate": self.f.subjects["gate"],
            "review": json.loads((self.temp / "review-verdict.json").read_bytes()),
        }
        self.f.vote["name"] = "Verdict " + fields["verdict"]
        for key, path in (("gate", gate), ("review", out)):
            self.assertEqual(
                path.read_bytes(),
                json.dumps(
                    self.f.subjects[key], sort_keys=True, separators=(",", ":")
                ).encode(),
            )
        return fields

    def test_paired_writers_to_single_local_observation(self):
        fields = self.pair()
        self.assertEqual(
            fields, {"verdict": "approve", "notes": "1", "blockers": "0", "codex": "0"}
        )
        self.assertEqual(self.f.subjects["gate"]["head_sha"], tw.H)
        self.assertEqual(
            self.f.predicates["review"]["severity"], {"blocker": 0, "note": 1}
        )
        seen = self.f.read()
        self.assertEqual(seen["gate"], self.f.subjects["gate"])
        self.assertEqual(seen["review"], self.f.predicates["review"])
        self.assertEqual(self.f.verified, ["review", "gate"] * 2)

    def test_current_attempts_bound_separately_and_in_full(self):
        self.f.g["run_attempt"] = 2
        self.f.r["run_attempt"] = 3
        self.env["GITHUB_RUN_ATTEMPT"] = "3"
        self.f.invocation = {"gate": 2, "review": 3}
        for job in self.f.gate_jobs:
            job["run_attempt"] = 2
        self.pair()
        self.assertEqual(self.f.subjects["gate"]["run_attempt"], 2)
        self.assertEqual(self.f.subjects["review"]["run_attempt"], 3)
        seen = self.f.read()
        self.assertEqual(
            (seen["gate"]["run_attempt"], seen["review"]["run_attempt"]), (2, 3)
        )

    def test_no_predeclared_head_or_attempt_in_any_entry(self):
        for name in (
            "gate-run.yml",
            "claude-review-request.yml",
            "claude-review.yml",
            "verdict.yml",
        ):
            path = WORKFLOWS / name
            workflow = path.read_text()
            with self.subTest(path=path):
                self.assertNotIn("AOS_WITNESS_HEAD_SHA", workflow)
                self.assertNotIn("run_attempt == 1", workflow)
                self.assertIn("vars.AOS_WITNESS_ENABLED", workflow)
                self.assertIn('test "$ENABLED" = true || exit 1', workflow)

    def test_review_session_checks_its_own_activation(self):
        workflow = (WORKFLOWS / "claude-review.yml").read_text()
        review = workflow.split("\n  review:\n", 1)[1].split(
            "uses: anthropics/claude-code-action@", 1
        )[0]
        self.assertIn("vars.AOS_WITNESS_ENABLED", review)
        self.assertIn('test "$ENABLED" = true || exit 1', review)
        self.assertIn('test "$CONFIGURED" = true || exit 1', review)

    def test_incomplete_platform_evidence(self):
        self.pair(macos="failure")
        self.assertNotEqual(
            self.f.subjects["gate"],
            json.loads(tw.w.c.receipt_subject(tw.w.REPO, self.f.g)),
        )
        self.f.g["conclusion"] = "failure"
        self.f.held()
        self.assertNotIn("gate", self.f.verified)

    def test_explicit_block(self):
        self.answer["verdict"] = "block"
        self.assertEqual(self.pair()["verdict"], "block")
        self.f.held()

    def test_blocker_decides(self):
        self.answer["blockers"] = [
            dict(file="README.md", line=1, title="Stale", description="Not on main")
        ]
        self.assertEqual(self.pair()["verdict"], "block")
        self.assertEqual(self.f.predicates["review"]["severity"]["blocker"], 1)
        self.f.held()

    def test_incomplete_review_not_admitted(self):
        for key, value in (
            ("INPUT_COMPLETE", "false"),
            ("INPUT_CUT", "1 file"),
            ("INPUT_REFUSED", "true"),
        ):
            with (
                self.subTest(key=key),
                patch.dict(self.env, {key: value}),
                self.assertRaises(SystemExit),
            ):
                self.decision()
        self.assertFalse(Path(self.env["GITHUB_OUTPUT"]).exists())

    def test_no_model_output(self):
        self.answer = {}
        with self.assertRaises(SystemExit):
            self.decision()
        self.assertFalse(Path(self.env["GITHUB_OUTPUT"]).exists())

    def test_requires_trusted_active_context(self):
        for key, value in (
            ("GITHUB_RUN_ATTEMPT", "0"),
            ("GITHUB_RUN_ATTEMPT", "1.5"),
            ("GITHUB_REF", "refs/heads/sample"),
            ("GITHUB_WORKFLOW_REF", ""),
            ("GITHUB_EVENT_NAME", "pull_request"),
            ("GITHUB_REPOSITORY", "other/repository"),
            ("ENABLED", ""),
            ("GITHUB_SHA", "4" * 40),
            ("HEAD_SHA", tw.M),
        ):
            with (
                self.subTest(key=key),
                patch.dict(self.env, {key: value}),
                self.assertRaises(SystemExit),
            ):
                self.decision("current")
        self.assertFalse(Path(self.env["GITHUB_OUTPUT"]).exists())

    def test_latest_pr_checked_at_decision(self):
        self.decision("current")
        self.f.pr["draft"] = True
        with self.assertRaises(SystemExit):
            self.decision()
        self.assertFalse(Path(self.env["GITHUB_OUTPUT"]).exists())

    def test_budget_requires_unique_trusted_association(self):
        budget = runpy.run_path("scripts/ci_review_budget.py")["budget"]
        for association in ("OWNER", "MEMBER", "COLLABORATOR", "NONE", "CONTRIBUTOR"):
            record = dict(
                number=7,
                state="open",
                head=tw.H,
                repo=tw.w.REPO,
                base="main",
                base_repo=tw.w.REPO,
                association=association,
                draft=False,
                created_at="2026-01-01T10:00:00Z",
                branch="sample",
            )

            def gh(args):
                return json.dumps(record) if "/commits/" in args[0] else ""

            admitted = budget(gh, tw.w.REPO, "claude-review.yml", tw.H, 61)
            self.assertEqual(
                admitted["skip"],
                "false"
                if association in ("OWNER", "MEMBER", "COLLABORATOR")
                else "true",
            )

    def test_review_reads_policy_from_its_own_checkout(self):
        write = runpy.run_path("scripts/ci_review_input.py")["write_input"]
        policy = (ROOT / "REVIEW.md").read_bytes()

        def gh(args):
            if "/files?" in args[0]:
                return b'{"filename":"REVIEW.md","status":"modified"}'
            if args[0] != "-H":
                return tw.H.encode()
            return b"proposed copy" if "/contents/" in args[-1] else b"+proposed copy"

        with contextlib.chdir(self.temp):
            Path("REVIEW.md").write_bytes(policy)
            dest = Path("review-input")
            self.assertEqual(
                write(
                    gh,
                    dict(
                        self.env, GH_REPO=tw.w.REPO, HEAD_FILES="1", REVIEW_POLICY="1"
                    ),
                    dest,
                ),
                [],
            )
            self.assertEqual((dest / "REVIEW.md").read_bytes(), policy)
            self.assertEqual((dest / "head/0001").read_bytes(), b"proposed copy")

    def test_proposed_review_workflow_is_only_numbered_data(self):
        write = runpy.run_path("scripts/ci_review_input.py")["write_input"]
        policy = (ROOT / "REVIEW.md").read_bytes()
        workflow = ".github/workflows/claude-review.yml"
        proposed = (
            WORKFLOWS / "claude-review.yml"
        ).read_bytes() + b"\n# Documentation only.\n"
        changes = {
            workflow: proposed,
            "REVIEW.md": b"Documentation only.\n",
            "CLAUDE.md": b"Description only.\n",
        }

        def gh(args):
            if "/files?" in args[0]:
                return b"\n".join(
                    json.dumps(dict(filename=key, status="modified")).encode()
                    for key in changes
                )
            if args[0] != "-H":
                return tw.H.encode()
            if "/contents/" in args[-1]:
                path, ref = args[-1].split("/contents/")[1].split("?ref=")
                self.assertEqual(ref, tw.H)
                return changes[path]
            return b"+# Documentation only.\n"

        with contextlib.chdir(self.temp):
            Path("REVIEW.md").write_bytes(policy)
            dest = Path("review-input")
            self.assertEqual(
                write(
                    gh,
                    dict(
                        self.env, GH_REPO=tw.w.REPO, HEAD_FILES="1", REVIEW_POLICY="1"
                    ),
                    dest,
                ),
                [],
            )
            self.assertEqual((dest / "REVIEW.md").read_bytes(), policy)
            index = json.loads((dest / "head/index.json").read_bytes())
            self.assertEqual([x["path"] for x in index], list(changes))
            for n, row in enumerate(index, 1):
                self.assertEqual(row["file"], f"review-input/head/{n:04d}")
                self.assertEqual(Path(row["file"]).read_bytes(), changes[row["path"]])
            self.assertFalse((dest / workflow).exists())
            self.assertFalse(Path(workflow).exists())
            self.assertFalse(Path("CLAUDE.md").exists())

    def test_all_trusted_review_checkouts_are_main_only(self):
        text = (WORKFLOWS / "claude-review.yml").read_text()
        self.assertEqual(text.count("uses: actions/checkout@"), 3)
        self.assertEqual(text.count("ref: ${{ github.sha }}"), 3)
        self.assertEqual(text.count("persist-credentials: false"), 3)
        self.assertIn("github.ref == 'refs/heads/main'", text)
        self.assertIn("HEAD_FILES: '1'", text)
        self.assertIn("REVIEW_POLICY: '1'", text)

    def test_origin_of_signatures(self):
        for name in ("gate-run.yml", "claude-review.yml"):
            workflow = (WORKFLOWS / name).read_text()
            signer = workflow.split(
                "\n  sign:\n" if name == "gate-run.yml" else "\n  attest:\n", 1
            )[1]
            self.assertIn('test "$ENABLED" = true || exit 1', signer)
            self.assertIn("id-token: write", signer)
            self.assertIn("attestations: write", signer)
            self.assertIn("create-storage-record: false", signer)
            self.assertNotIn("checkout@", signer)
            self.assertNotIn("continue-on-error", signer)
            self.assertNotIn("secrets.", signer)
            self.assertEqual(workflow.count("attestations: write"), 1)


if __name__ == "__main__":
    sys.addaudithook(tw.offline)
    unittest.main(verbosity=2)
