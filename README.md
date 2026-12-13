# aos-witness

A read-only replay of two Architect OS selectors against a witness PR.
This repository also contains two separate, inactive-by-default receipt
producers. The replay starts neither. It never uses an App credential,
creates a check, asks for a merge or authorizes either action.
**C-5b is not demonstrated.** The product Gate and resolver do not run here.

```mermaid
flowchart TD
    P[Delivery App opens a PR at head H] --> G[gate.yml]
    P --> Q[Claude review request]
    G --> R[gate-run.yml from main]
    R --> L[Linux: native witness tests on test merge]
    R --> M[macOS: native witness tests on test merge]
    L --> S[Sign C-12: no checkout]
    M --> S
    Q --> B[workflow_run on main: budget and complete input]
    B --> V[Federated read-only review]
    V --> D[Guarded verdict on main: no model or comment]
    D --> A[Sign C-5a: no checkout]
    O[Read-only dispatch on main: PR and H] --> T[Latest decisive review since PR creation]
    A -. signed review .-> T
    T --> W[Newest successful PR Gate for that head]
    S -. signed Gate .-> W
    W --> U[Re-read both selections, attempts and sources]
    U --> C[Log observation only: no check, no merge]
```

## Two producers, two independent receipts

The two Apps are already installed with separate roles
([§185](https://github.com/cdeust/architect-os/blob/2b881b0023375e9171b39c4c50a51476d85ab6ea/docs/design/journal/185.md#L151)).
For a two-App observation, the host uses `aos-livraison-cdeust` under the
[target's C-11 identity contract](https://github.com/cdeust/architect-os/blob/2b881b0023375e9171b39c4c50a51476d85ab6ea/docs/design/journal/213.md#L8-L13).
It opens a [non-draft PR](https://github.com/cdeust/architect-os/blob/2b881b0023375e9171b39c4c50a51476d85ab6ea/tools/deliver/src/domain/ports.ts#L158)
from this repository into `main`. The two producers take the head H from GitHub,
not a repository variable. Only [pull_request.opened](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#pull_request)
starts this bounded observation; a push to the bootstrap draft does not. Keep
the PR and base fixed while observing. Only `aos-verdict-cdeust` may issue
the named check from the protected product path. Neither App is called by
the replay. A PR opened by an operator cannot prove delivery by the App.

- **C-12.** The PR entry calls this witness's
  [reusable workflow](https://docs.github.com/en/actions/how-tos/reuse-automations/reuse-workflows)
  `gate-run.yml@main` without secrets or inputs. Both read-only jobs validate the
  actual test merge and its ordered parents, refuse changes to the test harness
  or policy, and run both Python suites on that merge with a clean environment.
  These are this repository's tests on Linux and macOS, **not** Architect OS's
  Cucumber/Stryker suites. Only the separate signer sees both job results. It
  reads no checkout or artifact. The two caller jobs require the signed run and
  true native job successes, not just a successful caller.
- **C-5a.** The permissionless request starts the review via
  [workflow_run](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#workflow_run)
  on the witness's own `main`. The request cannot supply a review. The canonical
  budget re-reads GitHub's unique trusted PR and requires the same head, then
  the trusted writer supplies the complete PR as data and policy from main.
  A partial or refused input stops before a model call. The reviewer has read
  tools only, no PR write or attestation scope. It must return a structured
  answer. A different job reconfirms the PR and runs the canonical schema,
  guard, verdict and count code. It discards the rendered comment instead of
  posting it. An explicit block or any blocker is a block. Only the final
  no-checkout signer attests the decision and tally. The Codex count is
  informational, not another approval.

Neither signer has a contents, PR or check write scope. Only the signers request
`attestations: write` and OIDC for [actions/attest](https://github.com/actions/attest/tree/1e69f48acb82d1966a394da916b4c1698aa569d6).
The model job separately requests OIDC for federation. Signing failure is fatal.
The witness never accepts an unsigned or merely observed result. A successful
review run can record a block: such a result stops the replay.

## What the read-only replay observes

The dispatch accepts a PR number and its exact head H on the witness's own
`main`. These identify a subject, not a choice of historical runs or outcomes.
The GitHub token is read-only. In particular:

1. [`_review_approves`](https://github.com/cdeust/architect-os/blob/2b881b0023375e9171b39c4c50a51476d85ab6ea/.github/workflows/pipeline-after-merge.yml#L626-L660)
   reads the review runs on `main` created **at or after PR creation** for H.
   Among successful runs with a decisive step, the greatest run ID decides.
   A block stops the observation if it is the latest verdict. A later
   skipped step does not displace it. A strict reader binds the
   selected step to its signed verdict, tally, PR number, H and exact attempt.
2. [`_pipeline_of_review`](https://github.com/cdeust/architect-os/blob/2b881b0023375e9171b39c4c50a51476d85ab6ea/.github/workflows/pipeline-after-merge.yml#L360-L389)
   reads the **newest successful** PR Gate for that review's head. It is not
   the newest run of any conclusion. The replay checks the PR association,
   effective Linux and macOS jobs, Gate receipt and its own exact attempt.
   Duplicate IDs, incomplete results, missing signatures or changes during
   observation stop the replay. No unverified selection prompts a fallback.
3. The Gate v1 subject signs H, not its base. The witness therefore binds the
   [signed source digest](https://github.com/sigstore/fulcio/blob/main/pkg/identity/github/principal.go)
   to the [test merge](https://docs.github.com/en/rest/pulls/pulls#get-a-pull-request)
   on `refs/pull/<number>/merge` with ordered parents (main, H). The review's
   signed source must be that main revision. Both verifications require
   [gh attestation verify](https://cli.github.com/manual/gh_attestation_verify)
   with the witness repository, exact workflow identity, issuer, predicate
   type and a hosted runner. Missing fields are not evidence.
4. Only two identical readings produce a log entry: repository, PR, H,
   base, test merge, the selected receipt data and a correlation SHA-256.
   No Actions output or artifact conveys a decision. This snapshot is not a
   transaction or a reusable grant.

The two selection functions are copied from the MIT-licensed resolver and
checked by AST, including the review selector nested in `witness.py` so its
receipt hook is local. The replay uses those selectors, **not** the resolver's
event entry. [`_source_run`](https://github.com/cdeust/architect-os/blob/2b881b0023375e9171b39c4c50a51476d85ab6ea/.github/workflows/pipeline-after-merge.yml#L392-L432)
requires a real completion event. [`resolve`](https://github.com/cdeust/architect-os/blob/2b881b0023375e9171b39c4c50a51476d85ab6ea/.github/workflows/pipeline-after-merge.yml#L706-L715)
can merge. Neither is called or simulated. Requiring signed receipts here
does not change the production observation flags or its trigger. No upstream
repository is fetched at runtime.

The 16 review support files listed by `verify_origin.py` are unmodified from
that same MIT source, including the review budget, input writer, rubrics, policy,
managed settings and publisher. `CLAUDE.md` is the witness's own compliance bar.
The two embedded receipt writers match the pinned workflow sources. Production
credentials, kernel changes, PR comment permissions and merge code are not copied.

## From this draft to one observation

**Draft switch, not an App requirement.** This PR does not change settings or
activate the experiment. `AOS_WITNESS_ENABLED` defaults to off. It must equal
`true` for the experiment to run. When active, each eligible new PR opening
can start a review. There is no separate SHA allowlist. Keep the experiment
off outside an authorized observation window.

**Producer contract.** The trusted files and workflows must be on the witness's
own `main`. The review budget reads GitHub's `author_association` itself. Its
[trusted set](scripts/ci_review_runs.py#L55-L62) is evaluated [here](scripts/ci_review_runs.py#L157-L175),
not configured by the operator. This is a review policy, not an App permission.
[§232](https://github.com/cdeust/architect-os/blob/2b881b0023375e9171b39c4c50a51476d85ab6ea/docs/design/journal/232.md#L66)
leaves the actual value returned for an App to observation. No refusal is inferred.
The review requires native subprocess isolation on its runner and the
[existing federated review path](.github/workflows/claude-review.yml) for this
workflow on `main` with available model capacity. No model result means no approval.

**Compatibility boundary.** A proposed change to the review workflow or
policy is review input, not policy. The offline case feeds documentation-only
edits to the real input writer and verifies they remain numbered data while
the policy comes from the trusted checkout. The native witness Gate continues
to require an unchanged harness. This is not a hosted proof for a PR changing
the review workflow.

## Evidence still owed

The product proof needs real delivery under C-11, both signed receipts,
the resolver's actual completion event and the verdict App's own check on H.
The owner-controlled [required check must name that App as its source](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets#require-status-checks-to-pass-before-merging).
GitHub's block in its absence, eligibility with the authentic check, and
completion by the canonical resolver are separate observations. A successful
dispatch log proves none of them, nor does it test an Architect OS release.
The log must not be used to issue a check or merge a PR.

## Offline replay

From this checkout, using Python 3.11+:

```sh
env -i PATH="$PATH" python3 -B -E -s test_witness.py
env -i PATH="$PATH" python3 -B -E -s test_producers.py
python3 -I -B verify_origin.py /path/to/architect-os-at-2b881b00
actionlint .github/workflows/*.yml
```

The suites exercise both writers, the two selectors and the CLI entry point
against disposable local records. They require no credentials and make no
network calls. They do not perform cryptography, establish App installation,
call a provider or publish a check. The origin comparison checks 33 definitions
by AST, the 16 review files and both writer bodies by content, without running
anything from the reference tree.
