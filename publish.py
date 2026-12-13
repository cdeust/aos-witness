"""Report one verified decision through the witness App. No merge or status endpoint."""

import json
import os
import re
import subprocess
import sys

from witness import APP, CHECK, ROOT, REPO, Target, Reader, c, number, integer


class Checks(Reader):
    def post(self, payload):
        result = subprocess.run(
            [
                "gh",
                "api",
                "--hostname",
                "github.com",
                "--method",
                "POST",
                ROOT + "/check-runs",
                "--input",
                "-",
            ],
            input=json.dumps(payload).encode(),
            capture_output=True,
            timeout=60,
            check=False,
        )
        # One write only. Ambiguous delivery must be reconciled, never blindly retried.
        c.require(result.returncode == 0, "Unconfirmed App response")
        return json.loads(result.stdout)


def matches(run, t, binding, app_id):
    c.require(
        run["name"] == CHECK
        and run["head_sha"] == t.head
        and run["external_id"] == binding
        and run["app"]["slug"] == APP
        and integer(run["app"]["id"]) == app_id
        and run["status"] == "completed"
        and run["conclusion"] == "success",
        "Expected an exact App-owned check",
    )
    return integer(run["id"])


def report(api, t, env):
    c.require(
        env["APP_SLUG"] == APP
        and number(env["INSTALLATION"]) == number(env["EXPECTED_INSTALLATION"]),
        "Unexpected verdict installation",
    )
    app_id = number(env["APP_ID"])
    binding = env["BINDING"]
    c.require(
        re.fullmatch(r"[a-f0-9]{64}", binding) and binding == env["RECONFIRMED"],
        "The two independent reads must agree",
    )
    path = f"{ROOT}/commits/{t.head}/check-runs?check_name={CHECK}&filter=all"
    prior = api.records(path, "check_runs")
    c.require(len(prior) <= 1, "Ambiguous check history")
    if prior:
        check_id = matches(prior[0], t, binding, app_id)
    else:
        sent = api.post(
            {
                "name": CHECK,
                "head_sha": t.head,
                "external_id": binding,
                "status": "completed",
                "conclusion": "success",
                "details_url": f"https://github.com/{REPO}/actions/runs/{number(env['GITHUB_RUN_ID'])}",
                "output": {
                    "title": "Gate and review receipts verified",
                    "summary": f"Witness PR #{t.pr}, head {t.head}. SHA-256 binding: {binding}. No merge.",
                },
            }
        )
        check_id = matches(sent, t, binding, app_id)
    saved = api.request("GET", f"{ROOT}/check-runs/{check_id}")
    c.require(matches(saved, t, binding, app_id) == check_id, "Check readback differs")
    return check_id


if __name__ == "__main__":
    try:
        check_id = report(Checks(), Target.from_env(), os.environ)
        print(
            f"Verified the App check on GitHub: https://github.com/{REPO}/runs/{check_id}"
        )
    except Exception:
        sys.exit("App check not confirmed. Inspect this head before another dispatch.")
