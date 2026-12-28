# APIWatch progress

## API document import

- Added browser-only OpenAPI 3 and Swagger 2.0 JSON preview and monitor draft creation.
- The frontend production build and all four Playwright workflows passed. The import workflow verified that document previews preserve the ordinary approval gate and only save the endpoint the user selects.

## Account self-service

- Added the dashboard profile page, authenticated password changes, and email-based recovery. The profile page keeps the account email visible and read-only.
- Isolated PostgreSQL reached revision `0003`, reported no Alembic schema drift, and passed all 61 backend tests with warnings treated as errors.
- The frontend production build and three Playwright scenarios passed in Edge. The account scenario completed profile changes, password changes, and email recovery at a 390-pixel viewport using a controlled mailbox. Live SMTP delivery was not exercised.

## Configurable HTTP monitoring

Revision `0002` introduced persisted methods and request configuration with GET defaults for existing monitors. The monitor form now collects params, headers, a credential reference, JSON bodies, and optional response assertions. The worker checks permissions again at execution time. Auth, configuration, destination-policy, and assertion failures are visible in check history and do not open downtime incidents.

- SQLite backend suite with warnings treated as errors reported 52 passed and one PostgreSQL-only skip.
- An isolated PostgreSQL run reported 53 backend tests passed, both Playwright flows passed, and no Alembic schema drift. The migration regression verified that a monitor and its check created at revision `0001` survive the upgrade.
- The TypeScript and Vite production build passed. Request, credential, and response processing were verified with controlled HTTP transports. No external production endpoint was used for enhancement testing.
- Operator approval still determines which exact test URLs accept write methods. Credentials must be provisioned locally before authenticated checks can run.

## Implemented

The Phase 0 health API and tests remain in place. The accelerated MVP adds PostgreSQL and Alembic, account registration and login, owner-scoped monitor management, scheduled checks, deterministic incidents, persisted alerts, analytics, a React dashboard, and an optional Gemini summary path. An optional portable PostgreSQL package runs solely from the project environment on Windows.

Monitors support creation, edits, pause and resume, archive, read-only archived history, and exact allowlist validation. The dedicated worker checks due monitors, records missed slots, stores sampled results and incidents in one transaction, and preserves notification records for delivery attempts.

## Verification

- Default pytest run with warnings treated as errors passed 22 tests. One test requires PostgreSQL and was skipped in that run.
- PostgreSQL verification applied Alembic revision `0001`, found no schema drift, and passed all 23 tests, including row locking, against real PostgreSQL 18.6.
- The Playwright scenario covers registration, monitor create/edit/pause/resume/archive, chart and sampled uptime, incident history, notifications, a mocked summary, and navigation at a mobile viewport.
- The regular Uvicorn and worker entry points started against PostgreSQL. The smoke run verified liveness, Swagger, registration, login, the empty dashboard, and rejection of a monitor when the allowlist is empty.
- The TypeScript and Vite production build passed. npm audit reported zero vulnerabilities, and pip check found no broken requirements.

## Remaining verification

- A real outbound check awaits an exact authorized public endpoint. HTTPX request behavior and monitoring results were verified with controlled transports and observations.
- SMTP delivery and Gemini require approved configuration. Tests simulated successful delivery, retry exhaustion, provider unavailability, and expected Gemini response choices. The controlled demo displays pending email and supplies a test summary.
- The learner has yet to record independent verification or demonstrated understanding. Use the [developer](DEVELOPER_GUIDE.md), [mentor](MENTOR_PREPARATION.md), and [demo](DEMO_GUIDE.md) guides.

## Actual development issues

- Monitor detail refresh now updates the status badge, metrics, and check history together. The browser scenario verifies that the monitor changes from Unknown to Up after refreshing.
- Concurrent demo requests exposed contention on the shared in-memory SQLite connection. The demo server now uses a disposable SQLite file so requests can use separate connections.
- The monitor page now offers **Run sample checks** in demo mode. Playwright uses this button to verify recovery and check history with a five-minute monitor.
- Live Beeceptor checks encountered a DNS64 answer that duplicated a native IPv4 address. The resolver now drops that duplicate before validating the remaining addresses, while continuing to reject unmatched translations and non-public destinations. The regression suite also isolates Gemini test settings from local credentials.

- Fixed the Phase 0 FastAPI test adapter deprecation by using direct HTTPX ASGI transport.
- Addressed the missing PostgreSQL service with the project-local portable database. Windows npm shims also misparsed the ampersand in the repository path, so frontend scripts invoke their local Node entry points directly.
- The frontend type check required the Vite client declarations for CSS imports. The chart loads in a separate bundle to keep the dashboard's entry chunk smaller.
- A browser test could match the outgoing notification rows while navigation was in progress. It now waits for the destination heading and scopes the link to the specific monitor route.
- If Git reports dubious ownership in an interactive Windows terminal, use `git -c "safe.directory=C:/L&C APIWatch" status --short --branch`. Global Git settings were left intact.

## TLS monitoring

- HTTPS monitors now show the last verified certificate expiry. The worker queues 30-, 7-, and 1-day warnings through the existing in-app and email channels.
- The TLS migration reached Alembic head `0003_tls` on isolated PostgreSQL with no schema drift, and all 57 backend tests passed. The frontend build and all three Playwright workflows in the local working tree passed. Certificate and email behavior used controlled fixtures.


## Clean Code review

Reviewed recovery and import paths. See [coverage and results](CODE_REVIEW.md) for pending modules.


## Repository review

Reviewed application, test and migration sources using the [findings and inventory](CODE_REVIEW.md). PostgreSQL verification passed 70 tests and Edge passed five scenarios. Credential ownership, worker capacity and historical target identity need follow-up.

## Authentication profiles and verification

Account claiming, ID-bound private profiles, protected scheduling, approved HTTP token acquisition, OAuth Client Credentials, user-facing management and authentication metrics are implemented. The isolated cluster reached Alembic 0007 with no drift. PostgreSQL pytest passed 111 checks including concurrent grant renewal and database ownership enforcement. Edge passed seven Playwright workflows. Frontend type checking and production build passed. The exported contract was compared with FastAPI and write-only fields were checked. See the [guide](AUTHENTICATION.md). External SMTP, live providers and production load have not been exercised. No operator credential import performed.
