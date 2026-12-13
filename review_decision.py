"""One C-5a publisher decision from trusted main, without a PR write token."""

import json
import os
import re
import runpy
import sys
from pathlib import Path

REPO = "cdeust/aos-witness"


def require(condition):
    if not condition:
        raise ValueError("Witness precondition not met")


def confirm():
    """Confirm this producer's own job and PR; never select a run or read a receipt."""
    env = os.environ
    source = REPO + "/.github/workflows/claude-review.yml@refs/heads/main"
    require(
        env["GITHUB_REPOSITORY"] == REPO
        and env["GITHUB_WORKFLOW_REF"] == source
        and env["GITHUB_EVENT_NAME"] == "workflow_run"
        and env["GITHUB_REF"] == "refs/heads/main"
        and env["ENABLED"] == "true"
    )
    runs = runpy.run_path(str(Path(__file__).parent / "scripts/ci_review_runs.py"))
    for name in ("PR", "GITHUB_RUN_ATTEMPT"):
        require(re.fullmatch(r"[1-9][0-9]{0,18}", env[name]))
    for name in ("GITHUB_SHA", "HEAD_SHA"):
        require(runs["SHA"].fullmatch(env[name]))
    pr = json.loads(
        runs["gh_api"](
            [
                "--hostname",
                "github.com",
                "--method",
                "GET",
                f"/repos/{REPO}/pulls/{env['PR']}",
            ]
        )
    )
    require(
        type(pr["number"]) is int
        and pr["number"] == int(env["PR"])
        and pr["state"] == "open"
        and pr["draft"] is False
        and pr["merged"] is False
        and pr["head"]["repo"]["full_name"] == pr["base"]["repo"]["full_name"] == REPO
        and pr["base"]["ref"] == "main"
        and pr["base"]["sha"] == env["GITHUB_SHA"]
        and pr["head"]["sha"] == env["HEAD_SHA"]
        and "do not merge" not in pr["title"].lower()
        and not any(x["name"].lower() in ("hold", "do-not-merge") for x in pr["labels"])
    )


def decide():
    env = os.environ
    require(
        env["INPUT_COMPLETE"] == "true"
        and env["INPUT_REFUSED"] == "false"
        and env["INPUT_CUT"] == "",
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
    require(
        receipt["main"](["fields"], {**env, "VERDICT": decision}) == 0,
    )
    publish.write_verdict(decision)


if __name__ == "__main__":
    try:
        require(sys.argv[1:] in (["current"], ["decide"]))
        confirm()
        if sys.argv[1] == "decide":
            decide()
    except Exception:
        sys.exit(
            "No witness review decision: admission, input or output was not confirmed."
        )
