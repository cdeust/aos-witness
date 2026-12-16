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
