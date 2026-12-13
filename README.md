# aos-witness

A witness repository for Architect OS. **C-5b is not demonstrated yet.** This draft
adds a manually dispatched consumer of two real GitHub attestations and an App
check. It neither manufactures the inputs nor merges a pull request.

## What must already be true

- A same-repository, open, non-draft PR targets `main`. Use a fresh head SHA, not a
  re-run or a previously judged head. Freeze the witness while recording the result.
- The witness itself has produced a successful `gate.yml` run on this pull request.
  Its reusable `gate-run.yml@refs/heads/main` has signed the C-12 receipt for both
  `gate-linux` and `gate-macos`. The reviewed SHA is the PR head, not its merge ref.
- The witness itself has produced a `claude-review.yml` workflow run from the same
  revision of `main` as the dispatch. The run names the head, publishes one
  unambiguous approval step and signs a matching C-5a verdict for that PR and head.
  A Codex count is not a second approval. No comment is a receipt.
- These **producer workflows are not installed by this PR**. There is deliberately
  no passing stand-in. Receipts for another repository or another signer cannot qualify.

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

## Owner-controlled prerequisites, not changes made by this PR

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

After separate approval and installation, first identify the source using an
authentic check on a bootstrap head. On **another** fresh PR with the rule in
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
python3 -I -B verify_origin.py /path/to/architect-os-at-2b881b00
actionlint .github/workflows/verdict.yml
```

The Python tests execute both script entry points against disposable local CLI
responses. They require no credentials and make no network calls. They do not
perform cryptography, establish App installation, call a provider or publish a
check. The origin comparison is an offline AST comparison against the pinned
workflow file, not execution of its contents.
