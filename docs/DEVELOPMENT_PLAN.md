# APIWatch development plan

The configurable HTTP monitoring enhancement adds method selection, validated request data, server-managed authentication, and response assertions. Revision `0002`, isolated PostgreSQL regression, and Playwright cover the enhancement. Protected monitoring now supports the bounded login flows described below.

The approved proposal remains the business baseline. Phase 0 supplied a running API and health contract. The accelerated MVP authorizes the remaining phases in dependency order.

| Milestone | Acceptance evidence | State |
| --- | --- | --- |
| 0. Foundation | Running health route, OpenAPI, and HTTP contract tests | Verified |
| 1. Database | PostgreSQL connectivity, Alembic upgrade and current revision, and metadata drift check | Verified on isolated PostgreSQL |
| 2. Authentication | Registration, Argon2id password hashing, duplicate handling, signed tokens, and protected access | Verified with automated tests |
| 3. Monitor management | Create, read, update, pause, resume, archive, validate settings, and scope by owner | Verified with API and browser tests |
| 4. Monitoring | Scheduling, persistence, missed slots, pause, rollback, and PostgreSQL worker lock contention | Verified with controlled observations. Live approved endpoint run pending. |
| 5. Incidents | Consecutive failures, slow checks, precedence, recovery, and unique events | Verified with automated tests |
| 6. Notifications | Persisted in-app and email records, retry limit, and delivery status | Verified with a controlled sender. Live SMTP pending. |
| 7. Analytics | Date-range history, sampled uptime, latency, status counts, and pagination | Verified with seeded checks |
| 8. Frontend | Account, dashboard, monitors, incident, and alert workflows call the API | Verified with Playwright using a controlled scenario |
| 9. AI | Aggregate-only input, grounded summaries, and provider failure isolation | Verified with a mock Gemini response. Live Gemini pending. |
| 10. Final verification | Regression, browser, build, startup, and diff review | See [progress](PROGRESS.md) for actual results and limits. |
| Account self-service | Profile edits, authenticated password changes, email recovery, and regression coverage | See [progress](PROGRESS.md) for verification and SMTP setup. |

## TLS monitoring

The TLS milestone covers verified expiry observations, 30-, 7-, and 1-day warnings, certificate changes, and browser visibility. See [TLS certificate monitoring](TLS_MONITORING.md).

## API document import

The document import milestone covers browser-only JSON parsing, operation preview, base URL override, and configuring one selected monitor at a time through the existing form.

## Approved authentication enhancement

1. Verify email and claim accounts with a fresh password. Test token expiry, reuse and session invalidation.
2. Migrate the schema, install owner-bound encrypted profiles, block implicit legacy access and validate protected checks.
3. Add profile management, safe probes, editor selection, rotation and revocation.
4. Add controlled custom token and OAuth providers with encrypted cache, coordinated renewal and bounded read retries.
5. Verify PostgreSQL, provider mocks, browser scenarios, TypeScript, production build and public API contract. See [progress](PROGRESS.md) and [operator guide](AUTHENTICATION.md).

Future scope includes domain ownership proof. Keep endpoint approval manual until separately authorized.
