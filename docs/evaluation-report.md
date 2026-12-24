# Acceptance evaluation

## Phase 7 evidence

On 2026-12-24, independently tested code revision
`37f4e84291d3643a72c6dbae9ea62cb097f87ca8` on Linux, Python 3.12.16 and
Node 24.22.1; subsequent changes were documentation only. Results are recorded
in this report and [PR #104](https://github.com/liangruibupt/cloudops-ai-mission-control/pull/104).

| Command | Result |
| --- | --- |
| `python -m app.auth.init_dev` | PASS; created a new local `.env`. |
| `NEXT_PUBLIC_DEMO_AUTH=true docker compose up -d --build` | PASS; built and started the stack; initializer exited successfully. API `/health` and web `/` returned HTTP 200. |
| `cd web && npm ci && npx playwright install chromium` | PASS. |
| `cd web && npx playwright test -c playwright.compose.config.ts` | PASS, **4/4** in 23.0s against the built Compose stack; includes service restart and persistence. |
| `cd web && npm run test:e2e` | PASS, 4/4 in 14.9s using the separate synthetic SQLite/eager harness. |
| `pip install -e ".[dev]"` | PASS. |
| `ruff check .` | PASS. |
| `python -m pytest -q` | PASS, 380 tests; one Starlette deprecation warning. |
| `cd web && npm run lint && npm run typecheck && npm test && npm run build` | PASS; 135 tests in 18 files, with a Vite configuration warning. |

The [T5 crew report](https://github.com/liangruibupt/cloudops-ai-mission-control/pull/103#issuecomment-8021519935)
reports 4/4 Compose tests passing on
`dc04c8691c760b398158903f7f51a4a08fe359be` after mock-provider remediation.
The [review](https://github.com/liangruibupt/cloudops-ai-mission-control/pull/103#pullrequestreview-6491365490)
accepted that report but did not independently run it. The PR's original 3/1
summary is superseded. The [CI run](https://github.com/liangruibupt/cloudops-ai-mission-control/actions/runs/51515046072)
passed verify, web and **synthetic** e2e jobs on that head, not Compose acceptance.
The actual Compose suite uses built web and API images, PostgreSQL, Redis and a
non-eager Celery worker, with seeded synthetic data, mock AI and simulated
cloud operations. It checks browser authentication and identity switching,
CORS, production guard, approvals, worker execution, audit and restart
persistence ([test source](../web/e2e/compose/stack.spec.ts)).
The synthetic `npm run test:e2e` instead uses SQLite and eager tasks.

The earlier gaps concerning demo seeding, runtime token entry, CORS and the
shared PostgreSQL worker are addressed in [Compose configuration](../compose.yaml)
and the [acceptance suite](../web/e2e/compose/stack.spec.ts). AI Agent and
Settings are implemented in their [pages](../web/app/ai-agent/page.tsx) and
[Settings component](../web/components/settings-page.tsx), not placeholders.
These are implementation and bounded test claims, not production certification.

**Not verified live — no Entra tenant available; mocked tokens only.** Live cloud
and AI integrations, actual cloud mutations, manual WCAG conformance and real
worker crash/Redis redelivery remain unverified. Compose restart persistence is
not a worker-crash or redelivery test. See [accessibility](accessibility.md)
and [failure recovery](failure-recovery.md). Docker and Chromium were
available for this local run; there were no environment blockers for the
checks listed above.

## Previous evaluation (2026-12-23)

Evaluated 2026-12-23 on Linux, Python 3.12.16 and Node 24.22.1.
The tested code head was `4f647f276d92bde691038ec931c9ebbd85800b4f`;
this report is a subsequent documentation-only change. The head's
[CI run](https://github.com/liangruibupt/cloudops-ai-mission-control/actions/runs/51369586551)
was in progress when checked (web job passed). The
[previous CI run](https://github.com/liangruibupt/cloudops-ai-mission-control/actions/runs/51368884068)
passed at `e4aad20a9b6e461716e4d7a577164ac69dd95dc7`, before the
large-inventory test was added. CI status after this report is **UNVERIFIED**.

## Checks

| Check | Result |
| --- | --- |
| `pip install -e ".[dev]"` | PASS |
| `ruff check .` | PASS, all checks passed |
| `python -m pytest -q` | PASS, 372 passed, 1 Starlette deprecation warning |
| `pytest --cov=app --cov-report=term-missing --cov-fail-under=80 --cov-report=xml:/tmp/cloudops-coverage.xml` | PASS, 372 passed, **93.56%** statement coverage, above 80%. Previous CI also measured 93.56% with 371 tests: [coverage artifact](https://github.com/liangruibupt/cloudops-ai-mission-control/actions/runs/51368884068/artifacts/17678665241). |
| `cd web && npm ci` | PASS, 542 packages installed, 0 audit vulnerabilities |
| `cd web && npm run lint` | PASS |
| `cd web && npm run typecheck` | PASS |
| `cd web && npm test` | PASS, 112 tests in 14 files, including 22 accessibility tests |
| `cd web && npm run build` | PASS |
| `cd web && npm run test:e2e` | PASS, 4 Playwright tests after `npx playwright install chromium`. First attempt failed to launch all four because the Chromium executable was missing. [Previous CI browser report](https://github.com/liangruibupt/cloudops-ai-mission-control/actions/runs/51368884068/artifacts/17677793101). |
| Accessibility | PASS for 22 mocked jsdom/axe component checks in `web/components/accessibility.test.tsx`, included in `npm test`. Full manual keyboard, 200% zoom, measured contrast, and screen-reader checks **UNVERIFIED**; they were not run for this evaluation. See [accessibility.md](accessibility.md). No WCAG conformance claim. |

## Scenarios

PASS below means the stated synthetic or test scope passed, not that live
cloud infrastructure or production guarantees were verified.

| Scenario | Status | Evidence and scope |
| --- | --- | --- |
| A: credential-free startup | PASS | `POSTGRES_PASSWORD=<generated local password> docker compose -p cloudops-evaluation up --build -d` completed without cloud credentials. All five services were running; PostgreSQL and Redis were healthy, web `/` returned HTTP 200, and API `/health` returned `{"status":"ok"}` after seeding. An initial API probe during startup was reset. The isolated stack and volume were removed. Protected browser workflows were not verified in Compose. |
| B: at least 200 resources, search/filter/sort/paging | PASS | `tests/test_resources.py::test_large_inventory_search_filter_sort_and_paging` passed with 225 resources in one tenant, 125 matching results across three pages, combined search/provider/type/tag filters and descending name sort. `test_list_search_and_filters` and `test_sorting_and_pagination` cover additional cases. Browser search and filter are exercised by `web/e2e/mission-control.spec.ts`; browser paging/sorting at this scale was not tested. |
| C: deallocated Azure VM investigation | PASS | `tests/test_agent_e2e.py::test_scenario_c_evidence_and_no_key_in_api_responses` checks timeline, activity logs, caller, hypothesis, confidence, next steps and persisted evidence references with synthetic data and a mock AI provider. The Playwright test `investigates the deallocated VM and displays its evidence` also passed. Live Azure and AI are **UNVERIFIED**. |
| D: preview and approval-gated restart | PASS | `tests/test_approvals_api.py::test_previews` includes restart preview; Playwright `approval gates restart and records execution` checks no pending execution, approval, one successful simulated execution and audit. `tests/test_automation.py::test_non_approved_requests_never_execute` covers pending/rejected/expired, and `::test_approved_execution_and_duplicate_delivery_are_idempotent` checks duplicate delivery and audit; these latter tests use stop, not restart. Live cloud execution and real-worker concurrency are **UNVERIFIED**. |
| E: tenant isolation | PASS | `tests/test_tenant_isolation.py` covers direct reads, lists, filters, mutations, investigation streams and agent tools across test tenants; Playwright `viewer cannot approve and another tenant's resource is hidden` also passed. Live multi-tenant deployment isolation is **UNVERIFIED**. |
| F: worker interruption | PASS | `tests/test_failure_recovery.py::test_worker_crash_reconciliation_preserves_evidence_and_blocks_redelivery`, `::test_reconciliation_fences_inflight_step` and `::test_retry_after_ambiguous_step_commit_is_idempotent` passed with fault injection. Interrupted investigations terminate rather than replay; committed evidence remains. Actual worker process termination and Redis redelivery were **UNVERIFIED**. See [failure-recovery.md](failure-recovery.md). |

## Delivered capabilities and limitations

The evaluated implementation includes synthetic inventory and telemetry,
investigation evidence and timelines, approval previews and audited automation,
tenant-scoped APIs, dashboard/cost views, and worker interruption reconciliation.
The checks above exercise these capabilities, not live service integrations.

- Entra was **not verified live**; authentication tests use mocked tokens.
  Cloud and AI integrations in the evaluated scenarios are mocked or simulated.
- Automation timeout is detected after the adapter returns; there is no hard
  cancellation. Adapter errors are not classified as transient.
- The full accessibility manual checklist is outstanding. The documented
  earlier browser spot check used an unavailable backend; it was not repeated
  here.

## Reproducible demo

From the repository root, with Docker, Python 3.12 and Node 24 installed.
Use a disposable local stack: the acceptance suite restarts services and writes
simulated records. No cloud credentials are required.

```bash
python -m app.auth.init_dev  # once only; refuses to overwrite .env
NEXT_PUBLIC_DEMO_AUTH=true docker compose up -d --build
docker compose ps
pip install -e ".[dev]"
python -m pytest -q tests/test_resources.py::test_large_inventory_search_filter_sort_and_paging \
  tests/test_agent_e2e.py::test_scenario_c_evidence_and_no_key_in_api_responses \
  tests/test_automation.py::test_non_approved_requests_never_execute \
  tests/test_tenant_isolation.py \
  tests/test_failure_recovery.py
cd web
npm ci
npx playwright install chromium
npm run test:e2e
npx playwright test -c playwright.compose.config.ts
```

Playwright starts its own synthetic API and web servers and exercises resource,
investigation, approval and isolation flows for `npm run test:e2e`; it is not
the Compose deployment. The final command targets the running Compose stack.
For repeat starts from the root, run
`NEXT_PUBLIC_DEMO_AUTH=true docker compose up -d --build` without reinitializing.
`docker compose down -v` from the root deletes the database volume.
For an interactive API-only walkthrough, see [README](../README.md#api-demo-walkthrough).
