"""One C-5a publisher decision from trusted main, without a PR write token."""

import os
from pathlib import Path
import runpy
import sys

import witness as w


def confirm():
    env = os.environ
    source = w.REPO + "/.github/workflows/claude-review.yml@refs/heads/main"
    w.c.require(
        env["GITHUB_REPOSITORY"] == w.REPO
        and env["GITHUB_WORKFLOW_REF"] == source
        and env["GITHUB_EVENT_NAME"] == "workflow_run"
        and env["GITHUB_REF"] == "refs/heads/main"
        and env["GITHUB_RUN_ATTEMPT"] == "1"
        and env["ENABLED"] == "true"
        and env["EXPECTED"] == env["HEAD_SHA"],
        "Expected an admitted main review",
    )
    target = w.Target(
        w.number(env["PR"]),
        w.c.full_sha(env["HEAD_SHA"]),
        w.c.full_sha(env["GITHUB_SHA"]),
    )
    w.current(w.Reader(), target)


def decide():
    env = os.environ
    w.c.require(
        env["INPUT_COMPLETE"] == "true"
        and env["INPUT_REFUSED"] == "false"
        and env["INPUT_CUT"] == "",
        "Review requires a complete input",
    )
    # Use the original publisher including the comment guard; drop the text.
    # No CLI 'post' branch, comment or step summary. The upstream fields
    # command independently compares verdicts and only then emits its tally.
    receipt = runpy.run_path(
        str(Path(__file__).parent / ".github/claude-review/receipt.py")
    )
    publish = receipt["publish"]
    answer = publish.parse(env["REVIEW"])
    publish.render(answer, env)
    decision = publish.verdict_of(answer, env)
    w.c.require(
        receipt["main"](["fields"], {**env, "VERDICT": decision}) == 0,
        "No concordant tally",
    )
    publish.write_verdict(decision)


if __name__ == "__main__":
    try:
        w.c.require(sys.argv[1:] in (["current"], ["decide"]), "Unknown review stage")
        confirm()
        if sys.argv[1] == "decide":
            decide()
    except Exception:
        sys.exit(
            "No witness review decision: admission, input or output was not confirmed."
        )
