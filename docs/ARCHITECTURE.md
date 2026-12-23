# APIWatch architecture

APIWatch is a modular monolith with two Python processes and a React client. The FastAPI process serves requests. A separate APScheduler process runs checks and email delivery. Both use one PostgreSQL schema under Alembic.

```mermaid
flowchart LR
    UI[React browser] --> API[FastAPI]
    API --> DB[(PostgreSQL)]
    Worker[APScheduler worker] --> DB
    Worker --> Targets[Approved public endpoints]
    Worker --> Mail[STARTTLS SMTP]
    API --> AI[Gemini]
```

| Boundary | Files and responsibilities |
| --- | --- |
| Configuration and data access | `backend/config.py`, `backend/db.py`, and `backend/models.py` load environment settings, open SQLAlchemy sessions, and define database entities. |
| HTTP API | `backend/main.py` wires routes, validation errors, and a local IP rate limiter. `auth.py` handles accounts and bearer tokens. `monitors.py` validates and manages owned monitors. `analytics.py` serves history, metrics, incidents, and notifications. |
| Worker | `backend/worker.py` picks due monitors and locks one per transaction. `request_config.py` validates request data and resolves account- and URL-bound credential references. `targets.py` pins a public IP and keeps the original HTTP and TLS hostname. It reads a bounded body only when assertions are configured. |
| Rules and delivery | `backend/incidents.py` updates streaks, monitor states, incidents, and alerts within the check transaction. `backend/notifications.py` processes persisted email records and retries. |
| AI | `backend/insights.py` aggregates recorded facts, calls Gemini for constrained choices, and renders the result from recorded values and approved suggestions. |
| Frontend | `frontend/src/App.tsx` defines routes and auth navigation. `api.ts` owns request handling and session token access. Feature pages query the real API. Vite proxies API calls in development. |

## Key consistency guarantees

- PostgreSQL row locks coordinate checks and edits. A scheduled slot has a database uniqueness constraint. Older missed slots are counted separately and a restart samples the latest due slot.
- Checks, streaks, resulting incident transitions, and queued notifications commit together. A partial unique index permits one open incident per monitor and incident type. A unique notification key prevents duplicate records for the same incident, event, and channel.
- SMTP delivery is at least once if a process dies after the provider accepts a message and before the database commits. Retries reuse the same Message-ID.
- `GET /health` stays independent of the database. The regular runtime requires PostgreSQL. SQLite is used by the default test fixture only.
- Migration `0002` adds a method and JSONB request configuration to monitors. Existing monitor rows default to GET with an empty request configuration. The API and worker apply the same method and credential policy, and only the worker contacts monitored endpoints.

## TLS monitoring

The worker reads the certificate from the pinned, verified HTTPS connection and evaluates warning thresholds while holding the monitor row lock. It reuses the existing incident and notification records.
