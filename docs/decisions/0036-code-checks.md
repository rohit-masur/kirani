# 0036 — Code checks beyond tests

- **Date:** 2026-12-11
- **Status:** accepted

## Context
Production step 1 (ADR 0032) runs the tests on GitHub. The owner asked what professional repos check
besides tests. Measured on the code: 55 lint findings (~15 needing a hand fix), 45 files not in one
format, 16 type-checking errors (111 in strict mode), no known-vulnerable packages, 87% test coverage.
GitHub's own code and secret scanning are paid for private repos.

## Options
1. Lint and formatting with ruff: one fast tool for likely bugs, import order, style and the common
   security patterns (the Bandit checks). A one-time cleanup, then each PR stays clean.
2. Type checking with mypy: catches wrong types and forgotten "nothing found" cases. Fix 16 errors
   once; strict mode is mostly noise at this size.
3. Security scans: pip-audit (known vulnerabilities in the pinned packages), gitleaks (secrets in the
   whole git history), shellcheck (deploy and backup scripts), and Dependabot (weekly update PRs and
   alerts; free for private repos).
4. A coverage report with pytest-cov: which lines the tests never run.

## Decision
1, 3 and 4; not mypy for now. Built as three PRs: formatting only, lint fixes, then the checks.
- A second CI job, **Checks**: `ruff check`, `ruff format --check`, `pip-audit` on the server's and
  the bot's pins, `shellcheck deploy/*.sh`, and gitleaks over the whole history (downloaded from its
  release and checked against the published checksums; `--redact` so a finding never prints a secret).
- The Tests job prints coverage and adds a table to the run's summary page. No minimum.
- `.github/dependabot.yml`: weekly PRs for pip (server and bot) and GitHub Actions.
- Settings in `pyproject.toml`; every rule switched off has its reason beside it. `spikes/` is left out.
- New dev-only packages: ruff, pytest-cov, pip-audit. Nothing new runs on the server or the Pi.

## Why
*(Claude's summary of the trade-offs of the options the owner picked. Owner, please confirm or reword.)*
These catch the common mistakes and the security problems that matter for a home service, for free,
with a small one-time cleanup. mypy was left out to keep the change small; revisit it if a bug slips
through that a type check would have caught. First runs: gitleaks found no secrets in 36 commits,
shellcheck one intended expansion (marked), pip-audit nothing.
