# APIWatch repository review

Reviewed the working tree including uncommitted account, TLS and import changes. Use the [first-edition chapters 1-10 checklist](CLEAN_CODE.md) for subsequent edits. The inventory below covers application code, styling, migrations, the local database runner and test code. Review status describes source inspection. Runtime coverage is listed separately.

## Open findings by priority

### Closed - credential ownership

Verified inbox claims and user-ID foreign keys replace the email-only rule. Legacy protected checks require explicit import.

### Medium - retention of test schemas

[Database fixtures](../tests/support.py) create a unique PostgreSQL schema on every invocation. [Fixture teardown](../tests/conftest.py) disposes the engine and leaves each schema in the verification cluster. Repeated verification grows the catalog. Give each run a disposable database lifecycle or track and clean only schemas created in that run with explicit database approval. Verify that schema counts return to baseline after a failing test. No schemas were manually removed. Chapters 7-9.

### Medium - reporting can mix different targets

[Incident summaries](../backend/insights.py#L118) and [time windows](../backend/analytics.py) group observations by monitor ID. A replacement URL keeps the ID, so a new incident's baseline can include the former endpoint. Historical incidents also display the current monitor name. Version the target on observations and incidents if per-endpoint historical comparisons are required. Test a URL change between two distinct latency distributions. This requires a schema and reporting decision. Chapters 2, 6, 8 and 10.

### Medium - worker capacity and delivery

[Polling](../backend/worker.py#L90) selects at most one concurrency-sized batch per five-second tick. At four slots, twelve ideal ticks start at most 48 checks per minute before long requests or rollbacks. This is a calculated ceiling. Repeated rollback leaves a row at the head of the due queue. Exercise more due monitors than slots with one failing observer and measure missed slots and fairness. [Email delivery](../backend/notifications.py#L57) holds its row lock through SMTP. If the server accepts an email and the commit fails, retry can duplicate delivery. Keep the stable Message-ID and test rollback after a fake send. Chapters 3, 7-10.

## Changes and evidence

| Area | Trigger and outcome | Regression evidence |
| --- | --- | --- |
| Monitor edits | Changing URL left downtime or latency incidents open. Success on a replacement could send a false recovery. URL changes now close them as TARGET_CHANGED in the edit transaction. Renaming preserves them. Certificate history resets on scheme or host changes. | The target-change test failed with an open incident before the fix and passes after. Archive and certificate tests also passed. |
| Reporting | A default seven-day window ending on 2 January of year 1 raised OverflowError. DateRange normalizes UTC inputs and returns 422 on overflow. The UI includes the final microseconds of a selected UTC day. | The API test reproduced the overflow and now gets 422. The frontend boundary was typechecked and built. |
| Request edits | A HEAD edit on a saved monitor with response assertions looked suspicious. The existing policy error derives from ValueError and the merged model rejects the edit. | Added a regression ensuring 422 and preservation of GET. It passed before the production changes. |
| Password recovery | The API emits one warning at startup listing missing configuration names. It preserves the generic 202 response and excludes addresses and credentials. The lifetime refactor from the preceding pass remains covered. | The missing-origin test starts the app and calls recovery twice. The fake mailbox tests exercise expiry, replay and delivery failure. |
| Incident and notification pages | An exact multiple of 25 enabled a useless next page. Fetch one extra row and render only 25. Key incident summary state by route ID so pending results cannot appear on a different incident. | Playwright checks 50 fake notices across two pages and returns to page one. Summary navigation was reviewed statically. |
| OpenAPI import | Keep the earlier split between reading a document and describing each operation. The backend still validates saved targets. | Playwright covers Swagger, OpenAPI, placeholders, explicit status selection and endpoint approval. |

## Clean Code review by responsibility

- **1-2, behavior and names.** Keep scheduled time, observed time, latency and certificate expiry distinct. TARGET_CHANGED explains why an incident closed without a recovery. Use the same event vocabulary in history and tests.
- **3-5, functions, comments and formatting.** Monitor edits and archive share incident closure. Keep the DNS64 comment beside address filtering because it explains a narrow exception. Keep migration ordering stable. The monitor details component still mixes actions, filtering and rendering. Extract check history when changing that workflow.
- **6 and 10, data and classes.** Keep database constraints and public response models separate. The partial unique index prevents duplicate active incidents. Request models validate structured data. The service owns the decision to close an incident. Avoid adding a generic base service for unrelated work.
- **7-8, errors and boundaries.** Preserve ownership queries, exact target approval at save and execution, controlled connection targets, bounded body reads, and aggregate-only AI input. Recovery diagnostics belong in server logs. A generic acceptance response protects the account lookup.
- **9, tests.** Keep external delivery and checks controlled. Test context matters. An initial browser run hit the shared authentication rate limit. The pagination test now intercepts only its notification data and uses an isolated browser session. The production rate limiter remains active.

## Verification

- Isolated PostgreSQL reached Alembic head 0004 with no detected schema changes. All 70 pytest cases passed with warnings treated as errors. All five Playwright scenarios passed in Edge.
- Frontend type checking and production build passed. Git diff whitespace check passed. Local environment and database files are ignored. Existing uncommitted work was included.
- The exported OpenAPI schema matches FastAPI across 16 paths after excluding the export's servers field. Direct dependency sections match the npm lockfile. Local Markdown link targets were checked by script.
- Tests used controlled targets, mailboxes and provider responses. Live SMTP delivery, real endpoint availability, third-party AI, load capacity and deployment configuration remain unverified. Generated dependencies, the binary proposal, local secrets and build outputs are outside the source inventory.

## Source inventory

55 files and 5,552 lines. Review combines the earlier pass with this follow-up. Counts include blanks. Recheck changed files on subsequent reviews.

| File | Lines | Review area |
| --- | ---: | --- |
| [backend/__init__.py](../backend/__init__.py) | 1 | Validation, ownership, state and failures |
| [backend/account_security.py](../backend/account_security.py) | 114 | Validation, ownership, state and failures |
| [backend/analytics.py](../backend/analytics.py) | 203 | Validation, ownership, state and failures |
| [backend/auth.py](../backend/auth.py) | 224 | Validation, ownership, state and failures |
| [backend/certificates.py](../backend/certificates.py) | 65 | Validation, ownership, state and failures |
| [backend/config.py](../backend/config.py) | 74 | Validation, ownership, state and failures |
| [backend/db.py](../backend/db.py) | 29 | Validation, ownership, state and failures |
| [backend/incidents.py](../backend/incidents.py) | 78 | Validation, ownership, state and failures |
| [backend/insights.py](../backend/insights.py) | 149 | Validation, ownership, state and failures |
| [backend/main.py](../backend/main.py) | 76 | Validation, ownership, state and failures |
| [backend/models.py](../backend/models.py) | 125 | Validation, ownership, state and failures |
| [backend/monitors.py](../backend/monitors.py) | 193 | Validation, ownership, state and failures |
| [backend/notifications.py](../backend/notifications.py) | 100 | Validation, ownership, state and failures |
| [backend/request_config.py](../backend/request_config.py) | 226 | Validation, ownership, state and failures |
| [backend/targets.py](../backend/targets.py) | 246 | Validation, ownership, state and failures |
| [backend/worker.py](../backend/worker.py) | 152 | Validation, ownership, state and failures |
| [frontend/e2e/account.spec.ts](../frontend/e2e/account.spec.ts) | 50 | Browser workflow and isolation |
| [frontend/e2e/monitor.spec.ts](../frontend/e2e/monitor.spec.ts) | 137 | Browser workflow and isolation |
| [frontend/e2e/open-api-import.spec.ts](../frontend/e2e/open-api-import.spec.ts) | 79 | Browser workflow and isolation |
| [frontend/index.html](../frontend/index.html) | 14 | Routing, form state, API contracts and rendering |
| [frontend/playwright.config.ts](../frontend/playwright.config.ts) | 31 | Routing, form state, API contracts and rendering |
| [frontend/src/AccountPages.tsx](../frontend/src/AccountPages.tsx) | 197 | Routing, form state, API contracts and rendering |
| [frontend/src/App.tsx](../frontend/src/App.tsx) | 70 | Routing, form state, API contracts and rendering |
| [frontend/src/IncidentPages.tsx](../frontend/src/IncidentPages.tsx) | 135 | Routing, form state, API contracts and rendering |
| [frontend/src/LatencyChart.tsx](../frontend/src/LatencyChart.tsx) | 17 | Routing, form state, API contracts and rendering |
| [frontend/src/MonitorPages.tsx](../frontend/src/MonitorPages.tsx) | 316 | Routing, form state, API contracts and rendering |
| [frontend/src/OpenApiImportPage.tsx](../frontend/src/OpenApiImportPage.tsx) | 142 | Routing, form state, API contracts and rendering |
| [frontend/src/RequestEditor.tsx](../frontend/src/RequestEditor.tsx) | 162 | Routing, form state, API contracts and rendering |
| [frontend/src/api.ts](../frontend/src/api.ts) | 168 | Routing, form state, API contracts and rendering |
| [frontend/src/main.tsx](../frontend/src/main.tsx) | 9 | Routing, form state, API contracts and rendering |
| [frontend/src/openApiImport.ts](../frontend/src/openApiImport.ts) | 134 | Routing, form state, API contracts and rendering |
| [frontend/src/style.css](../frontend/src/style.css) | 157 | Routing, form state, API contracts and rendering |
| [frontend/src/ui.tsx](../frontend/src/ui.tsx) | 95 | Routing, form state, API contracts and rendering |
| [frontend/vite.config.ts](../frontend/vite.config.ts) | 11 | Routing, form state, API contracts and rendering |
| [migrations/env.py](../migrations/env.py) | 28 | Schema, constraints and revision order |
| [migrations/script.py.mako](../migrations/script.py.mako) | 22 | Schema, constraints and revision order |
| [migrations/versions/0001_create_apiwatch_schema.py](../migrations/versions/0001_create_apiwatch_schema.py) | 118 | Schema, constraints and revision order |
| [migrations/versions/0002_configurable_monitor_requests.py](../migrations/versions/0002_configurable_monitor_requests.py) | 27 | Schema, constraints and revision order |
| [migrations/versions/0003_account_recovery.py](../migrations/versions/0003_account_recovery.py) | 25 | Schema, constraints and revision order |
| [migrations/versions/0003_tls_monitoring.py](../migrations/versions/0003_tls_monitoring.py) | 25 | Schema, constraints and revision order |
| [migrations/versions/0004_account_tls_merge.py](../migrations/versions/0004_account_tls_merge.py) | 14 | Schema, constraints and revision order |
| [scripts/local_postgres.py](../scripts/local_postgres.py) | 160 | Local setup and verification lifecycle |
| [tests/__init__.py](../tests/__init__.py) | 1 | Fixtures, assertions and isolation |
| [tests/conftest.py](../tests/conftest.py) | 34 | Fixtures, assertions and isolation |
| [tests/e2e_server.py](../tests/e2e_server.py) | 89 | Fixtures, assertions and isolation |
| [tests/support.py](../tests/support.py) | 60 | Fixtures, assertions and isolation |
| [tests/test_accounts.py](../tests/test_accounts.py) | 175 | Fixtures, assertions and isolation |
| [tests/test_certificates.py](../tests/test_certificates.py) | 77 | Fixtures, assertions and isolation |
| [tests/test_configurable_requests.py](../tests/test_configurable_requests.py) | 273 | Fixtures, assertions and isolation |
| [tests/test_gemini.py](../tests/test_gemini.py) | 37 | Fixtures, assertions and isolation |
| [tests/test_health.py](../tests/test_health.py) | 24 | Fixtures, assertions and isolation |
| [tests/test_mvp_api.py](../tests/test_mvp_api.py) | 165 | Fixtures, assertions and isolation |
| [tests/test_postgres.py](../tests/test_postgres.py) | 41 | Fixtures, assertions and isolation |
| [tests/test_targets.py](../tests/test_targets.py) | 79 | Fixtures, assertions and isolation |
| [tests/test_worker.py](../tests/test_worker.py) | 99 | Fixtures, assertions and isolation |

## Authentication increment

Closed the previous ownership finding by requiring inbox control and immutable user-ID bindings. The worker no longer resolves credentials through an email. The reviewed modules are auth, account security, models and revisions 0005-0007, profiles, profile service, vault, request validation, target transport, token endpoint and provider, monitor CRUD, worker, analytics, frontend profile, editor and account routes, and their tests.

Chapters 1-3 and 10: provider parsing, cryptographic storage and monitoring decisions have distinct callers. Chapters 4-6: the cache transaction comment explains separation from the due-monitor transaction, and public response models omit all encrypted inputs. Chapters 7-9: malformed, cross-owner and expired secrets stop before the target. HTTPX tests inspect pinned outbound requests. PostgreSQL rejects a foreign binding, and the detached worker test independently rejects a forged reference. Concurrent renewal is exercised with separate sessions. The rotation regression caught a form submission error in browser automation and now checks that the saved form never redisplays provider credentials.

Verification: 111 PostgreSQL tests with warnings treated as errors, seven Edge scenarios, production build and TypeScript passed. Deployment-specific provider and mail delivery checks remain open. The pre-existing capacity, reporting, delivery and test schema findings are outside this enhancement.
