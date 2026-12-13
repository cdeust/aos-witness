# aos-witness

A single-head witness for the **verdict and forge integration** in Architect OS.
It does not run the Architect OS product Gate. **C-5b is not demonstrated yet.**
This branch contains both producers and a manually dispatched consumer. They
are not activated by this change. Nothing here merges a pull request.

```mermaid
flowchart TD
    P[Fresh owner-selected PR head] --> G[gate.yml]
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
    U --> C[App check on PR head and readback]
```

## Two producers, two independent receipts

The owner selects **one fresh head** before a new, open, non-draft, same-repo
PR targeting `main`. Only [pull_request.opened](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#pull_request)
starts the observation. A push to an existing PR, a new attempt or a transition
out of draft is not a new experiment. Freeze the PR and base for its duration.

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
   run for each role, a single first attempt for this one-shot experiment and exact
   PR/head/base associations. It never searches for an older successful verdict.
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

## Owner-controlled prerequisites, not changes made by this PR

Before opening an observation PR, the owner must independently verify:

1. These exact workflows and trusted files have been reviewed and installed on
   the witness's default branch `main`. No competing tag named `main`. Actions,
   GitHub-hosted Ubuntu and macOS runners, attestation and verification must
   be available. The reviewer checks native subprocess isolation on Ubuntu
   without changing kernel policy. Failure stops before a model call.
2. The PR author has GitHub's `OWNER`, `MEMBER` or `COLLABORATOR` association.
   In particular, do not assume the delivery App qualifies. If it does not,
   the real delivery-identity observation is still outstanding. Do not relax
   the budget or substitute a PR from a different identity as proof.
3. Federation is authorized specifically for the witness review workflow on
   `main`, and the account has model capacity. The existing federation
   identifiers are required by the [pinned action configuration](.github/workflows/claude-review.yml).
   No fallback provider or token. Missing configuration, a provider refusal,
   exhausted quota or missing result cannot produce approval.
4. App and environment prerequisites below are independently confirmed. Only
   after that does the owner opt in with repository variables
   `AOS_WITNESS_ENABLED=true` and `AOS_WITNESS_HEAD_SHA` set to the exact
   lowercase 40-hex commit **before opening** a new PR. They are configuration,
   not substitutes for signatures. A new observation needs a new opt-in SHA.

An operator must separately confirm the installation of `aos-verdict-cdeust`
on this repository with its existing Checks permission. The proposed protected
environment `aos-verdict` must be restricted to the branch `main` only, not tags.
Its private configuration is managed by the owner, not by a PR. It uses
`AOS_VERDICT_APP_ID` (numeric App ID), `AOS_VERDICT_INSTALLATION_ID`
(a separate value) and the environment-only secret slot `AOS_VERDICT_PRIVATE_KEY`.
No key belongs in an issue, a PR, a log or this repository. The pinned action
accepts the numeric App ID; its documented preferred input for future upgrades is
the client ID. Do not equate any of these identifiers.

Publication stays off unless the repository owner separately enables
`AOS_WITNESS_ENABLED` with the exact string `true` after validating the environment.
A skipped job is not the named check. An executed workflow is not evidence that
the check is required. Only the owner can bind the
[required check to the App](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets#require-status-checks-to-pass-before-merging).
If GitHub cannot select the source with existing permissions, stop. Do not use
"Any source", add permissions or change a production rule as part of this test.

## Evidence still owed

After separate approval and installation, collect both signed receipts on a
bootstrap PR and dispatch the consumer on main with that exact PR and head.
Use the authentic check to identify the source. On **another** fresh PR with the rule in
effect, record GitHub's block for the specifically missing check. After both real
receipts exist, dispatch the workflow on `main` with that PR number and its exact,
unchanged head SHA. Record the two producer links, dispatch, App check URL, ID and
binding, the current source-bound rule and GitHub's merge eligibility on that same
head. No merge is performed. This does not establish a completed merge, the
other witness observations, or any protection on a production repository.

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
