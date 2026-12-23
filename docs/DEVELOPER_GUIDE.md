# APIWatch developer guide

## Project layout

| Path | Responsibility |
| --- | --- |
| `backend/main.py` | Builds the FastAPI app, adds middleware, and registers routes. |
| `backend/config.py`, `backend/db.py` | Load secrets and settings from the environment. Open one SQLAlchemy session per request or worker transaction. |
| `backend/models.py`, `migrations/versions/0001_create_apiwatch_schema.py` | Define entities and the initial versioned PostgreSQL schema. |
| `backend/auth.py`, `backend/monitors.py` | Implement accounts, signed bearer tokens, ownership checks, and monitor operations. |
| `backend/worker.py`, `backend/request_config.py`, `backend/targets.py` | Run scheduled checks, authorize request options, and enforce the network policy at connection time. |
| `backend/incidents.py`, `backend/notifications.py` | Apply deterministic rules and handle alerts, email attempts, and retries. |
| `backend/analytics.py`, `backend/insights.py` | Query persisted history, calculate metrics, and generate grounded incident summaries. |
| `frontend/src` | React views, route navigation, API client, chart, and styles. |
| `tests`, `frontend/e2e` | API, worker, rule, database, and end-to-end browser tests. |
| `scripts/local_postgres.py` | Starts optional loopback PostgreSQL using project-local files. Runs migration, test, and browser checks against an isolated instance. |

## Trace a request

1. In `frontend/src/MonitorPages.tsx`, `MonitorForm` reads input and calls `request()` in `api.ts`.
2. The API client adds the bearer token and sends JSON to `/api/monitors`. Vite forwards it to Uvicorn in development.
3. FastAPI validates `MonitorInput`, resolves `current_user()`, and injects a database session. `add_monitor()` validates the approved URL and locks the owner row before checking the quota and inserting.
4. The response is serialized with camel-case API fields. The form navigates to the new monitor detail page.

Registration stores an Argon2id hash. Login verifies the password and signs a one-hour token. Private requests validate signed claims and retrieve the account. Scope data queries by user ID before operating on a resource. Monitor ownership lives in `owned_monitor()`. Archived monitors retain read access for owners and are excluded from worker and edit paths.

## Database and worker

One user owns many monitors. Each monitor owns many checks, missed slot groups, and incidents. Notifications link the owner and an incident. PostgreSQL constrains duplicate check slots and duplicate notification events. Alembic applies schema changes in order and records the revision.

`main()` in `backend/worker.py` schedules `poll_monitors()`, `poll_email()` if configured, and `prune_history()`. Each check locks one due monitor with `SKIP LOCKED`. The worker records missed slots and advances the schedule, samples the approved URL, stores the result, and commits with any incident transitions and alerts. If the transaction fails, the slot remains eligible for another pass.

`observe_saved_monitor()` loads the configured method, parameters, headers, and optional body and assertions. `observe()` checks approval again, resolves and pins a public IP, and calls `read_response()`. The request keeps the original HTTP authority and TLS server name. Credential values are resolved by account and target on demand. The worker disables redirects and proxies, and reads the body only for bounded assertions.

## Incident and integration flow

- `apply_incident_rules()` tracks consecutive availability failures and slow successful checks. Two availability failures open DOWN. Unexpected auth failures, configuration errors, rejected targets, and failed assertions break the downtime streak. Three slow successes open DEGRADED. A successful check recovers DOWN. A successful check at or below the threshold recovers DEGRADED.
- `enqueue_alert()` creates in-app and email records inside the transaction. `deliver_next()` claims a pending email with a row lock, records the attempt, and calls the sender. SMTP failure can be retried three times.
- `calculate_metrics()` uses SQL aggregates over recorded samples. A sample that returns the expected status contributes to uptime and latency, even if its latency crosses the degradation threshold.
- `incident_insights()` reads bounded aggregate values. Gemini returns validated selections. `grounded_summary()` inserts recorded numbers into the summary and maps suggestions to approved text. Provider errors are returned to the summary request independently from worker processing.

## Testing and debugging

- Run `python -m pytest -q -W error` in the project virtual environment. The default database fixture applies the migration to a disposable SQLite database. The portable PostgreSQL verification command exercises real PostgreSQL locks and migrations with the same core suite.
- Browser tests start an isolated backend and Vite. The browser performs real HTTP requests and triggers controlled check results. A test double supplies the AI response.
- For an API debugging session, open VS Code's integrated terminal, start Uvicorn from the root, and use the Swagger page to inspect request shapes. Set a breakpoint in `add_monitor()` using the VS Code Python debugger with module `uvicorn`, args `backend.main:app --host 127.0.0.1 --port 8000`, and reload disabled.
- For worker debugging, run `python -m backend.worker` with the same configuration as the API. Start with the worker logs and `GET /api/monitors/{id}/checks`. Compare the scheduled slot, response status, and error type.
- For frontend debugging, use the browser Network panel to inspect requests, HTTP errors, and the rendering path. Use a test account and keep copied logs free of bearer tokens.

The password hasher, SMTP sender, observer, and AI provider are concrete integrations. The worker accepts an observer callable and the mail worker an email sender so tests can provide controlled results. The incident rule entry point owns state transitions while data and HTTP wiring remain separate. These boundaries apply single responsibility and dependency inversion where they simplify verification.

## TLS monitoring

See the [TLS monitor walkthrough](TLS_MONITORING.md) for setup, worker flow, notification behavior, and connection limitations.
