# AGENTS.md — instructions for coding agents (Copilot remote crews)

This repository is worked on by a remote fleet of GitHub Copilot cloud agents. A crew receives one task issue labelled `pipeline:task` + `crew:<name>`.

## Verify commands

> **Not set yet: this project has no code yet.** The **first requirement** (project scaffold) must
> choose the stack, add a CI workflow that runs on `pull_request`, and replace the placeholders
> below and in `.pipeline/config.json` with the real commands. Until then there is nothing to verify:
> say so in the PR's **Evidence** section.

```bash
# install
TBD: set by the scaffold task (e.g. npm ci | pip install -r requirements.txt)
# lint
TBD: set by the scaffold task (e.g. npm run lint | ruff check .)
# test
TBD: set by the scaffold task (e.g. npm test | python -m pytest -q)
```

Once they are set, run all of them before you open or update a PR. Paste the commands and the
summary of their output into the PR's **Evidence** section.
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
