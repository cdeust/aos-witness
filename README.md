# aos-witness

A single-head witness for the **verdict and forge integration** in Architect OS.
It does not run the Architect OS product Gate. **C-5b is not demonstrated yet.**
This branch contains both producers and a manually dispatched consumer. They
are not activated by this change. Nothing here merges a pull request.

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
    S --> T[Manual dispatch on main: verify both]
    A --> T
    T --> U[Recheck binding in protected environment]
    U --> C[Verdict App check on H and readback]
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
the PR and base fixed while observing. Only `aos-verdict-cdeust` publishes
the named check. A PR opened by an operator cannot prove delivery by the App.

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
review run can record a block: only **approval** can qualify for an App check.

## Decision and emission are separate

1. **Verify the two witness receipts** accepts only `pr` and `head` on the witness's own
   `main`. It reads GitHub metadata, not PR files. It requires a unique successful
   run for each role and exact PR/head/base associations. Each receipt must
   bind the current attempt of its own run, in both subject and signed invocation.
   Those attempt numbers need not be equal or start at one for this observation.
   An additional run for either role is ambiguous, not a choice between verdicts.
   The witness neither starts a retry nor searches for an older success.
2. The Gate v1 subject signs the head, not the tested base. The witness therefore
   requires that the [signed source digest](https://github.com/sigstore/fulcio/blob/main/pkg/identity/github/principal.go)
   of the gate match GitHub's [current test merge](https://docs.github.com/en/rest/pulls/pulls#get-a-pull-request)
   on `refs/pull/<number>/merge` with exactly two ordered parents (main, head).
   The review's source must be the main revision. Absent certificate fields,
   a pending test merge or different parents stop the workflow. The hosted
   producer must still run the tests on that checkout; a signature alone does not
   prove the producer's implementation.
3. The canonical readers reconstruct both subjects locally and call
   [gh attestation verify](https://cli.github.com/manual/gh_attestation_verify)
   with the witness repository, exact workflow identity and issuer, the respective
   predicate types and GitHub-hosted runners only. The workflow fails closed on
   missing or ambiguous evidence. The two jobs must agree on a SHA-256 digest of
   repository, PR, head, main revision, test merge, gate and signed review. This digest is for
   correlation, not a substitute for either signature.
4. Only a separate, protected job may publish. It repeats verification from the
   same immutable workflow revision before using the
   [pinned GitHub App action](https://github.com/actions/create-github-app-token/tree/f418cff399f7aef4c2f0ad47e25ca7a6abbdd6fc)
   for the witness only. The job token is read-only. Only the App receives
   [Checks: write](https://docs.github.com/en/rest/checks/runs#create-a-check-run).
   The publisher requires the expected installation ID and App slug and checks
   the App ID, external ID, name, head, status and conclusion on readback. A repeat
   of the same decision can confirm an existing check, not publish a second one.
   There is no blind write retry. A failed readback does not establish that no check
   was created; reconcile that head before taking any action.

The signed predicate **types** refer to Architect OS; the signers, repository,
run/attempt, PR and head must belong to `cdeust/aos-witness`. The 31 definitions
in `receipts.py` come directly from the
[Architect OS resolver](https://github.com/cdeust/architect-os/blob/2b881b0023375e9171b39c4c50a51476d85ab6ea/.github/workflows/pipeline-after-merge.yml)
under its MIT license. We call the strict reader functions directly, **not** the
observation, fallback or merge paths. No upstream repository is fetched at runtime.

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

**Emitter contract.** Dispatch the consumer on witness `main` with the PR number and
H only after both signed receipts exist. The protected `aos-verdict` environment
is for the `main` branch only. Its workflow interface uses `AOS_VERDICT_APP_ID`,
`AOS_VERDICT_INSTALLATION_ID` and the environment-only secret slot
`AOS_VERDICT_PRIVATE_KEY`. It never uses the delivery identity. Neither App needs
additional permissions for this workflow. No key belongs in a log, PR or checkout.

**Forge contract.** A skipped job is not the named check. The owner-controlled
[required check must name the verdict App as source](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets#require-status-checks-to-pass-before-merging).
A published check by itself does not prove that the branch rule requires it.

## Evidence still owed

For the same PR and head H, record the C-11 delivery evidence, the source-bound
rule, GitHub's block specifically for the missing check, both signed producer
receipts, the dispatch, the verdict App check URL, ID and binding, then GitHub's
merge eligibility. If an initial check is needed to register the expected
source, that bootstrap observation does not establish enforcement. Record
enforcement separately under the active rule. The workflow never merges;
eligibility is not a completed merge or a result for a production repository.

This is a one-shot witness, not a continuously updated verdict. GitHub checks are
commit-scoped, not PR-scoped. A later change of PR, head, base, run or attempt
invalidates this observation; use a new dedicated SHA. The dispatch neither
revokes prior checks nor provides a transaction between GitHub metadata reads and
a check write. A general rollout needs its own lifecycle review.

## Offline replay

From this checkout, using Python 3.11+:

```sh
env -i PATH="$PATH" python3 -B -E -s test_witness.py
env -i PATH="$PATH" python3 -B -E -s test_producers.py
python3 -I -B verify_origin.py /path/to/architect-os-at-2b881b00
actionlint .github/workflows/*.yml
```

The offline suites exercise both writers, the decision scripts and the App
entry point against disposable local CLI responses and synthetic review data.
They require no credentials and make no network calls. They do not
perform cryptography, establish App installation, call a provider or publish a
check. The origin comparison checks the 31 definitions by AST and the review files
and writer bodies by content, without running anything from the reference tree.
