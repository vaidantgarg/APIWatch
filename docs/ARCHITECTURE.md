# APIWatch architecture

## Account self-service

`backend/auth.py` handles profile and password routes. `backend/account_security.py` stores a reset-token digest and expiry on the user record and sends account mail through the existing SMTP transport. A conditional database update replaces the password, consumes the reset link, and increments the session version in one transaction. Authentication checks that version on every protected request.

The React profile page calls the authenticated account routes. Recovery emails use the configured frontend origin. The reset page reads the token from the URL fragment, removes the fragment, and submits the token in the request body.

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

## API document import

The React importer reads local files and passes only the chosen monitor fields into the existing form. The authenticated create endpoint remains responsible for checking endpoint and write-method approval, applying quota, and saving the monitor.


## Target changes

Changing a monitor URL closes open availability and latency incidents with TARGET_CHANGED in the same transaction. A change of scheme or hostname also clears certificate observations and closes certificate warnings. A path-only edit keeps the certificate context. Historical checks stay grouped by monitor ID.

## Verified authentication profiles

The existing FastAPI process authenticates an APIWatch user and passes its database identity to the profile service. The worker has no browser token. It loads the saved monitor's user ID and checks the binding again. Static credentials and token-provider inputs pass through the same owner and destination policy. DNS ownership checks remain deferred.

~~~mermaid
flowchart LR
  Client[React profile form] --> API[FastAPI]
  API --> Policy[Account and destination policy]
  Policy --> Vault[Authenticated encryption]
  Vault --> DB[(PostgreSQL)]
  Worker[Scheduled worker] --> Policy
  API --> Probe[Authorized read probe]
  Probe --> Provider[Credential provider]
  Worker --> Provider
  Provider --> DB
  Provider --> Login[Approved HTTPS login]
  Provider --> Target[Approved HTTPS resource]
  Target --> Rules[Results and incident rules]
~~~

Profiles and cached grants use separate encryption contexts. A composite foreign key matches the monitor owner to the profile owner. A database lease coordinates login across processes. The lease transaction ends before contacting the provider, separate from the monitor scheduling lock. A matching lease and version must still exist to publish ciphertext. Rotation or revocation invalidates the old revision and access grant. An already dispatched request cannot be recalled.

The API handles HTTP contracts, the profile service enforces scope, the vault handles authenticated storage, the endpoint adapter bounds provider responses, and the token provider handles renewal. The scheduler still owns scheduling, history and incident decisions. See [flow and operating limits](AUTHENTICATION.md).
