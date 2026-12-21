# APIWatch progress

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

- Fixed the Phase 0 FastAPI test adapter deprecation by using direct HTTPX ASGI transport.
- Addressed the missing PostgreSQL service with the project-local portable database. Windows npm shims also misparsed the ampersand in the repository path, so frontend scripts invoke their local Node entry points directly.
- The frontend type check required the Vite client declarations for CSS imports. The chart loads in a separate bundle to keep the dashboard's entry chunk smaller.
- A browser test could match the outgoing notification rows while navigation was in progress. It now waits for the destination heading and scopes the link to the specific monitor route.
- If Git reports dubious ownership in an interactive Windows terminal, use `git -c "safe.directory=C:/L&C APIWatch" status --short --branch`. Global Git settings were left intact.
