# AGENTS.md — instructions for coding agents (Copilot remote crews)

This repository is worked on by a remote fleet of GitHub Copilot cloud agents. A crew receives one task issue labelled `pipeline:task` + `crew:<name>`.

## Verify commands

The owner fills these in at onboarding. Keep them in sync with `.pipeline/config.json`.

```bash
# install
# e.g. npm ci | pip install -r requirements.txt
# lint
# e.g. npm run lint | ruff check .
# test
# e.g. npm test | python -m pytest -q
```

Run all of them before you open or update a PR. Paste the commands and the summary of their output into the PR's **Evidence** section.

## Rules

- One task → one PR → `Closes #<task>` in the PR body.
- Small, complete, tested changes. Keep within the task's scope.
- Never commit secrets, tokens, keys, or real infrastructure identifiers (account IDs, IPs, hostnames).
- Do not modify these without an explicit task:
  - `.github/workflows/`
  - `.github/agents/`
  - `AGENTS.md`
  - `.pipeline/`
- Never skip, delete or weaken tests to make CI pass.
- When review feedback arrives, fix it on the same branch and reply with what changed.
