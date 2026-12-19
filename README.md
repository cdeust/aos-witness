# aos-witness
Witness repository of architect-os: bench for the verdict required check (C-5b) and third-party delivery (C-11). No product code.

## The verdict check (C-5b)

`verdict.yml` posts the check `aos-verdict` with the App `aos-verdict-cdeust`, from a run of the file as `main` holds it
(`workflow_run`, woken by `request.yml`, whose conclusion it never reads). The App key is a secret of the environment
`verdict`, whose one deployment branch is `main`. The decision compares two commits, the head that woke it and `main`
as it stands: `failure` when the head is behind `main`, when the list of files may be cut (300, the limit of compare),
when compare lists no file for commits ahead, or when a file under `.github/` or `CODEOWNERS` changes; `success`
otherwise. Only the first attempt of a run posts. The ruleset of `main` is to require `aos-verdict` from that App alone
(`integration_id`), with the strict policy (a head behind `main` cannot merge).

**The admin path.** A change of `.github/` or `CODEOWNERS` never gets `success` here: the owner merges it through the
one bypass actor of the ruleset, the repository role admin in mode `pull_request` (a merge of a pull request, never a
push, and recorded as a bypass). No window opens in which the requirement is off.

**What the bench proves, and what it does not.** It proves where the check comes from and who can post it. The file
rule stands for the receipts architect-os will verify (its gate and its review); it is not a review. A pull request
from a fork gets no check and cannot merge.

## Delivery by a GitHub App (C-11)

The repository owner can run [Delivery witness](https://github.com/cdeust/aos-witness/actions/workflows/delivery.yml) on `main` to check that
`aos-livraison-cdeust` publishes a branch and opens a pull request that wakes the separate verdict workflow.
This bench has no model calls. The product's intent, specification and plan still need their own acceptance runs.

Configure the `delivery` environment for the branch `main` only. Set the environment variable
`AOS_DELIVERY_APP_CLIENT_ID` and environment secret `AOS_DELIVERY_APP_PRIVATE_KEY` for the delivery App installed
on this repository. Leave the verdict identity in its own environment. The
[pinned token action](https://github.com/actions/create-github-app-token/tree/f418cff399f7aef4c2f0ad47e25ca7a6abbdd6fc)
requests write access to contents and pull requests in this repository only and revokes its token after the job.

1. Dispatch once from the Actions page. Only the first attempt can publish. An outdated dispatch stops before publication.
2. Follow the run summary to the PR. Confirm the author is `aos-livraison-cdeust[bot]` and the only addition is
   `receipts/<run-id>.md`. The branch is `delivery/witness-<run-id>`.
3. Check that the required `aos-verdict` on that exact head succeeded and came from `aos-verdict-cdeust`.
   A successful publication alone proves only the delivery half. Record the run, PR, head and check URLs.
4. Close the trial PR without merging and delete its branch after checking the head still matches the summary.
   If publication stopped after branch creation, inspect the branch and any PR before removing it.
   A new dispatch uses a new run ID and never updates an existing reference.
