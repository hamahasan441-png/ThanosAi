# Contributing

## Branches

- `main` is the integration branch.
- Work happens on a branch named `phase-NN-short-topic` or a fix branch.
- Do not force-push `main`.

The owner may push while the ruleset bypass is in place. Everyone else should open a pull request. Required checks, once confirmed from a real Actions run, are the CI jobs that this repository can actually pass.

## Reviews

A change that touches `docs/SECURITY_POLICY.md`, the live-trading validator, auth, or order routing needs a human review even if the author is an agent. Agents do not approve their own security changes.

## Tests

Run the commands in `docs/TESTING_STRATEGY.md` that apply to the files you changed. Paste the summary into the checkpoint or the pull request. If a tool is missing, write `NOT RUN` and the reason.

## Style

- Python: ruff selects `E`, `F`, `I`, and `UP`. Line length 100. First-party packages are `app` and `ai`.
- Kotlin: official style, JVM 17.
- Do not reformat unrelated files.

## Commits

Explain the behavior change. Do not commit `.env`, keystores, or `local.properties`.

## Docs

If you add a module behavior, update `docs/MODULE_REGISTRY.md` in the same change. Do not mark `VERIFIED` without a `Validation:` line that names the command and a pass result.

## Secrets

`scripts/check_secrets.py` must pass. Placeholders in `.env.example` stay obvious (`change-me`) and must not be real credentials.
