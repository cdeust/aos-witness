# aos-witness

Two isolated receipt producers for a bounded Architect OS integration experiment.
Both require explicit activation. This repository does **not** host a verdict consumer,
manual replay workflow, GitHub App client or merge path. The only resolver
tested is Architect OS's own, directly from a pinned, trusted local checkout.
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
    S -. receipt only .-> X[No hosted consumer on this witness]
    A -. receipt only .-> X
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
these workflows. A PR opened by an operator cannot prove delivery by the App.

- **C-12.** The PR entry calls this witness's
  [reusable workflow](https://docs.github.com/en/actions/how-tos/reuse-automations/reuse-workflows)
  `gate-run.yml@main` without secrets or inputs. Both read-only jobs validate the
  actual test merge and its ordered parents, refuse changes to the test harness
  or policy, and run the producer tests on that merge with a clean environment.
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
A successful review can record a block. Only the canonical resolver interprets
the two receipts together; neither producer decides whether to merge.

## One resolver, no hosted copy

No workflow selects a pair of runs, consumes both receipts, creates a verdict App check, or merges.
The product entry is
[`resolve` on workflow_run](https://github.com/cdeust/architect-os/blob/2b881b0023375e9171b39c4c50a51476d85ab6ea/.github/workflows/pipeline-after-merge.yml#L706-L715).
A manual dispatch cannot supply that event. A second implementation, even
one checked by AST, could drift or reach a different decision.

The local-only compatibility test verifies the SHA-256 of that entire
workflow in a trusted **local** Architect OS checkout before compiling its
unaltered Python body. It exercises both completion orders against synthetic
records and tests the actual bytes of both writers. Verification responses
are fixtures. The test stops at the exact merge request **before any write**.
Nothing in the hosted jobs imports this test, downloads a product checkout
or runs a pull request's review policy. The test grants no authority.

`verify_origin.py` reproduces only what the independent producers need:
16 unchanged MIT-licensed review dependencies including policy, and the two
inline writer bodies required by signers with no checkout. Their hashes
are pinned; regenerate, do not edit them. The surrounding workflow jobs are
witness-specific. No reader of signed receipts or selection logic is exported.

## From this draft to one witness delivery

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
completion by the canonical resolver are separate observations. Passing local
tests prove none of them. Gate v1 signs the head, not its base.
The test merge and parents are checked by the native jobs; this repository
does not verify a hosted certificate or prove immutable source provenance.

## Offline checks

From the checkout root, Python 3.11+. Set `AOS` to an existing trusted local
checkout of `cdeust/architect-os` at `2b881b0023375e9171b39c4c50a51476d85ab6ea`.
Neither a network fetch nor credentials are needed. Only the producer suite
runs on hosted runners; the integration test requires this separate local source.

```sh
env -i PATH="$PATH" python3 -B -E -s test_producers.py
python3 -I -B verify_origin.py "$AOS"
env -i PATH="$PATH" python3 -B -E -s test_witness.py "$AOS"
actionlint .github/workflows/*.yml
```

To regenerate the exports into a **new** directory for comparison only,
run `python3 -I -B verify_origin.py "$AOS" "$NEW_DIRECTORY"`. It never
overwrites an existing directory. The regular comparison reconstructs the
same exports in memory and checks every byte.
