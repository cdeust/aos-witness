"""Verify the vendored receipt functions against a local, pinned Architect OS checkout."""

import ast
from hashlib import sha256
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
review_subject _count _verdict_of_receipt read_review_receipt _pipeline_of_review
""".split()


def extract(workflows):
    raw = (Path(workflows) / PATH).read_bytes()
    if sha256(raw).hexdigest() != DIGEST:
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


# Files copied verbatim under the same MIT license, never from a pull request.
VENDORED = (
    ".github/claude-review/comment-guard.py",
    ".github/claude-review/credential-shapes.json",
    ".github/claude-review/managed-settings.json",
    ".github/claude-review/publish.py",
    ".github/claude-review/receipt.py",
    ".github/claude-review/review.schema.json",
    ".github/claude-security-review/publish.py",
    ".github/claude/model.py",
    ".github/claude/models.json",
    "REVIEW.md",
    "packages/sandbox/rubrics/conformity.json",
    "packages/sandbox/rubrics/correctness.json",
    "packages/sandbox/rubrics/security.json",
    "scripts/ci_review_budget.py",
    "scripts/ci_review_input.py",
    "scripts/ci_review_runs.py",
)
WRITERS = {
    ".github/workflows/gate-run.yml": "9b52b92e0b3aeedb92789ff6a70687da5900177a39d2dfb0e04250a18b46151c",
    ".github/workflows/claude-review.yml": "8f0888611ed054d426871a5a577ef642f9b3cd79d3d01adbcc2339ce533a2846",
}


def writer(text):
    return textwrap.dedent(
        text.split("<<'RECEIPT'\n")[1].split("\n          RECEIPT")[0]
    )


def check(workflows):
    here = Path(__file__).parent
    for name in VENDORED:
        if (here / name).read_bytes() != (Path(workflows) / name).read_bytes():
            raise SystemExit(f"Vendored file differs: {name}")
    print(f"{len(VENDORED)} files match the pinned review policy and implementation")
    for name, digest in WRITERS.items():
        raw = (Path(workflows) / name).read_bytes()
        if sha256(raw).hexdigest() != digest or writer(raw.decode()) != writer(
            (here / name).read_text()
        ):
            raise SystemExit(f"Unverified receipt writer: {name}")
    print(f"{len(WRITERS)} receipt writers match {PIN}")
    expected, src = extract(workflows)
    local = ast.parse(Path(__file__).with_name("receipts.py").read_text())
    actual = [n for n in local.body if not isinstance(n, (ast.ImportFrom, ast.Import))]
    if list(map(ast.dump, actual)) != list(map(ast.dump, expected)):
        raise SystemExit("Canonical reader differs")

    # The canonical approval function is nested only to bind its strict
    # receipt reader locally. No global hook, fake event or merge operation.
    def approval(tree):
        matches = [
            n
            for n in tree
            if isinstance(n, ast.FunctionDef) and n.name == "_review_approves"
        ]
        if len(matches) != 1:
            raise SystemExit("Expected one canonical approval selector")
        return ast.dump(matches[0])

    observer = ast.parse((here / "witness.py").read_text())
    if approval(ast.parse(src).body) != approval(ast.walk(observer)):
        raise SystemExit("Canonical approval selector differs")
    print(f"{len(expected) + 1} definitions match {PIN}:{PATH}")


if __name__ == "__main__":
    check(sys.argv[1])
