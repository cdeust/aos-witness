"""Verify the vendored receipt functions against a local, pinned Architect OS checkout."""

import ast
import hashlib
from pathlib import Path
import sys
import textwrap

PIN = "2b881b0023375e9171b39c4c50a51476d85ab6ea"
DIGEST = "855f14a07463f17071ea8145c32b76bb8f83bfd177738f0fd7ba0a4498652318"
PATH = ".github/workflows/pipeline-after-merge.yml"
NAMES = """
PostMergeError require full_sha _validate_run _validate_jobs _pr_identity
RECEIPT_SIGNER RECEIPT_REF RECEIPT_PREDICATE RECEIPT_ISSUER RECEIPT_JOBS RECEIPT_TIMEOUT_S
receipt_subject verify_receipt gh_attestation_verify _effective_jobs
REVIEW_PATH REVIEW_EVENT REVIEW_BRANCH REVIEW_TITLE VERDICT_JOB VERDICT_STEPS
_reviewed_head _pull_request _verdict_of VERDICT_PREDICATE VERDICT_FIELDS
review_subject _count _verdict_of_receipt read_review_receipt
""".split()


def extract(workflows):
    raw = (Path(workflows) / PATH).read_bytes()
    if hashlib.sha256(raw).hexdigest() != DIGEST:
        raise SystemExit(
            f"Wrong source digest. Expected cdeust/architect-os@{PIN}:{PATH}"
        )
    src = textwrap.dedent(
        raw.decode().split("<<'PY'\n", 1)[1].split("\n          PY", 1)[0]
    )
    nodes = {}
    for node in ast.parse(src).body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            nodes[node.name] = node
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            nodes[node.targets[0].id] = node
    return [nodes[n] for n in NAMES], src


def check(workflows):
    expected, _ = extract(workflows)
    local = ast.parse(Path(__file__).with_name("receipts.py").read_text())
    actual = [n for n in local.body if not isinstance(n, (ast.ImportFrom, ast.Import))]
    if list(map(ast.dump, actual)) != list(map(ast.dump, expected)):
        raise SystemExit("Canonical reader differs")
    print(f"{len(expected)} definitions match {PIN}:{PATH}")


if __name__ == "__main__":
    check(sys.argv[1])
