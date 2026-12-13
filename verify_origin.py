"""Build and check only the producer exports from a pinned, offline Architect OS tree."""

import sys
import textwrap
from hashlib import sha256
from pathlib import Path

PIN = "2b881b0023375e9171b39c4c50a51476d85ab6ea"
DIGEST = "855f14a07463f17071ea8145c32b76bb8f83bfd177738f0fd7ba0a4498652318"
PATH = ".github/workflows/pipeline-after-merge.yml"
PRODUCERS = {
    ".github/claude-review/comment-guard.py": "1243f244a820c2755276ae9bc70278daa924c7b3fc81fff1c5079c1f5154fbc8",
    ".github/claude-review/credential-shapes.json": "34b8c048fd1eed83c981a4a49df3f9358a5f8b34f810294ad9a22a95398a1523",
    ".github/claude-review/managed-settings.json": "0df902e083a08850520ff58cf27d854ff6efb408bf51a6d591900ef249f73d05",
    ".github/claude-review/publish.py": "962fc407dc6c9c98344b4206fabdc394e355059dcf8361922b89a6646be73e1e",
    ".github/claude-review/receipt.py": "0d726c04ed0b54795a3adbf2557f6006eadf5faa45dc82747c935ee9f8b6d7c0",
    ".github/claude-review/review.schema.json": "3b080736fe0e8172b24f87044037cdcb7f676334e941871ce343402f51ba9a24",
    ".github/claude-security-review/publish.py": "037d99ba9c97bef117b4de984f9c5883fc4da099ba2707fb423d9cdf4868c20a",
    ".github/claude/model.py": "799ca8e8cf873602259bd87a5e8107c45b188d2e17fd7c6debf2d8c255f871db",
    ".github/claude/models.json": "88f8d7daf22dd86e14dda0094827f376b67109ee184acb378a35a8a26d2deb0e",
    "REVIEW.md": "154d1d3a322c7f307aadfbb7933da9404609382b808165eb357365ac453875b7",
    "packages/sandbox/rubrics/conformity.json": "b0742214f602e6ef5efbd924e788f61a88f4e20193fa16fb6f6df3442840d3e4",
    "packages/sandbox/rubrics/correctness.json": "c3c6ff3d7d62ab5bbd11ccf53a722b4a0fd2fca93bff4196700b4addce6ab8f2",
    "packages/sandbox/rubrics/security.json": "96efae00f47cd413eff2bb7edef3c6179ac3af49c547416574b64350236ea4d3",
    "scripts/ci_review_budget.py": "c62add36bae6387c5612ce33912bb7ca0c596e2925738854b737c1d26ad9e507",
    "scripts/ci_review_input.py": "f1a70641702791f3a9d3752f72ed972c7062187244c870390ce582866dc6ad5a",
    "scripts/ci_review_runs.py": "e793a559b9716719331a565170db5c7c4003b1901ae14730938d6b5a39ec3be6",
}
WRITERS = {
    ".github/workflows/gate-run.yml": "9b52b92e0b3aeedb92789ff6a70687da5900177a39d2dfb0e04250a18b46151c",
    ".github/workflows/claude-review.yml": "8f0888611ed054d426871a5a577ef642f9b3cd79d3d01adbcc2339ce533a2846",
}


WRITER_BODIES = {
    ".github/workflows/gate-run.yml": "9c026c8db101ddb8f805778481f5f24e25f066ffdd44d0180c58bde6e941f7ee",
    ".github/workflows/claude-review.yml": "9591008db11db4f3ad395752b74ba7a0ac7d00ebc0ed5a8b99f3fe42ae59b538",
}


def section(text):
    start = "<<'RECEIPT'\n"
    end = "\n          RECEIPT"
    if text.count(start) != 1 or text.count(end) != 1:
        raise ValueError("Expected one embedded receipt writer")
    before, middle = text.split(start)
    body, after = middle.split(end)
    return before + start, body, end + after


def writer(text):
    return textwrap.dedent(section(text)[1])


def pinned(root, name, digest):
    raw = (Path(root) / name).read_bytes()
    if sha256(raw).hexdigest() != digest:
        raise ValueError(f"Expected cdeust/architect-os@{PIN}:{name}")
    return raw


def exports(source):
    """Regenerate the unchanged files and both inline blocks, not a local resolver."""
    for name, digest in PRODUCERS.items():
        yield name, pinned(source, name, digest)
    for name, digest in WRITERS.items():
        skeleton = (Path(__file__).parent / name).read_bytes().decode()
        before, _, after = section(skeleton)
        body = section(pinned(source, name, digest).decode())[1]
        yield name, (before + body + after).encode()


def check(source):
    for name, expected in exports(source):
        if (Path(__file__).parent / name).read_bytes() != expected:
            raise ValueError(f"Producer export differs: {name}")


if __name__ == "__main__":
    if len(sys.argv) == 2:
        check(sys.argv[1])
        print(f"{len(PRODUCERS)} producer files and {len(WRITERS)} signers match {PIN}")
    elif len(sys.argv) == 3:
        # Only a new output directory. Never overwrite this checkout.
        dest = Path(sys.argv[2])
        generated = list(exports(sys.argv[1]))
        dest.mkdir()
        for name, data in generated:
            target = dest / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
    else:
        raise SystemExit("verify_origin.py AOS_CHECKOUT [NEW_EXPORT_DIRECTORY]")
