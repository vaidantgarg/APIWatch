# APIWatch

APIWatch monitors approved HTTP endpoints, records availability and latency, detects incidents, and presents checks, alerts, and AI-assisted summaries in a React dashboard.

## Run locally on Windows

Open the repository in VS Code and use PowerShell terminals rooted at `C:\L&C APIWatch`. This workspace uses Python 3.15.2, Node.js 26.7.0, and npm 11.19.0. Use `npm.cmd` in PowerShell.

```powershell
if (-not (Test-Path .venv)) { python -m venv .venv }
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
npm.cmd --prefix frontend ci
```

### Use project-local PostgreSQL

In a first terminal, install the optional portable PostgreSQL dependency and start a cluster on loopback. It stores data and generated credentials in the ignored `.local/postgres` directory.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-local-db.txt
.\.venv\Scripts\python.exe -m scripts.local_postgres
```

In a second terminal, select the generated database settings, apply migrations, and start the backend.

```powershell
$env:APIWATCH_ENV_FILE = '.local/postgres/.env'
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --no-proxy-headers
```

In a third terminal, start the scheduled worker.

```powershell
$env:APIWATCH_ENV_FILE = '.local/postgres/.env'
.\.venv\Scripts\python.exe -m backend.worker
```

In a fourth terminal, start the frontend.

```powershell
npm.cmd --prefix frontend run dev
```

Open the [dashboard](http://127.0.0.1:5173), [Swagger UI](http://127.0.0.1:8000/docs), or [service liveness](http://127.0.0.1:8000/health). Stop the API and worker before stopping PostgreSQL. Press **Ctrl+C** in each terminal.

### Use an existing PostgreSQL service

Create an application role and an application-owned database. Copy `.env.example` to a new private `.env`, then set `APIWATCH_DATABASE_URL` and a random `APIWATCH_JWT_SECRET` of at least 32 bytes. Follow the same migration, API, worker, and frontend commands with `APIWATCH_ENV_FILE` unset. URL-encode special characters in database credentials. See the [demo guide](docs/DEMO_GUIDE.md) for database setup details.

### Configure integrations

- Set `APIWATCH_APPROVED_URLS` to a JSON array of exact, authorized public HTTP(S) URLs in `.env`. An empty list disables outbound monitoring. Restart the backend and worker after changing it.
- Set `APIWATCH_SMTP_HOST`, `APIWATCH_SMTP_PORT`, and `APIWATCH_SMTP_FROM` for STARTTLS email. Add SMTP username and password if required. In-app alerts are available independently. Pending email stays queued when SMTP is unconfigured.
- Set `APIWATCH_GEMINI_API_KEY` and `APIWATCH_GEMINI_MODEL` for an approved Gemini model and key. Gemini selects summary emphasis and investigation steps from a bounded schema. APIWatch inserts actual recorded statistics.

### Configure a synthetic request

Add or edit a monitor, choose a method, and use **Params**, **Headers**, **Authorization**, **Body**, and **Assertions**. Enter the approved base URL in the endpoint field and add query parameters under **Params**. Existing monitors use GET. HEAD supports status checks. POST, PUT, and PATCH require an explicit method approval for an endpoint you control and have verified to be non-destructive.

For an authorized test endpoint, replace the example URL below in the root `.env`. Restart the API and worker after changing these settings.

```dotenv
APIWATCH_APPROVED_URLS=["https://qa.example.com/probe"]
APIWATCH_APPROVED_WRITE_METHODS={"https://qa.example.com/probe":["POST"]}
```

For an authenticated HTTPS endpoint, add a server-side credential reference to the same ignored `.env`. In this example, the monitor owner must sign in with `tester@example.com`. The form uses the reference name `qa-probe`. The secret value stays on the server.

```dotenv
APIWATCH_MONITOR_CREDENTIALS={"qa-probe":{"owner_email":"tester@example.com","url":"https://qa.example.com/probe","kind":"bearer","secret":"replace-locally"}}
```

For **API key** authentication, set `kind` to `api_key` and optionally add `header_name` (default `X-API-Key`). For **Basic** authentication, set `kind` to `basic`, add `username`, and put the password in `secret`. Each reference is scoped to one account and one exact HTTPS URL. Use dummy credentials and sample payloads with public mock services.

A POST body such as `{"sample":true}` sends JSON. JSON assertions use dotted paths such as `result.items.0.ok`. Use the JSON literal `true` for an equality check or plain text for **Response contains text**. With no assertions the worker reads response headers only. It reads at most 64 KiB for assertions and retains only the status, latency, and result code. See the [requirements](docs/PROJECT_REQUIREMENTS.md) for outcome rules and limits.

## Test

```powershell
.\.venv\Scripts\python.exe -m pytest -q -W error
npm.cmd --prefix frontend run build
$env:PLAYWRIGHT_CHANNEL = 'msedge'
npm.cmd --prefix frontend run test:e2e
```

The default Python and browser tests use a disposable SQLite test database and controlled observations. Exercise the migrations, PostgreSQL transaction behavior, and browser workflow together using the optional portable PostgreSQL dependency and the following command.

```powershell
$env:PLAYWRIGHT_CHANNEL = 'msedge'
.\.venv\Scripts\python.exe -m scripts.local_postgres --verify --browser
```

[Project requirements](docs/PROJECT_REQUIREMENTS.md) · [Architecture](docs/ARCHITECTURE.md) · [Developer guide](docs/DEVELOPER_GUIDE.md) · [Demo guide](docs/DEMO_GUIDE.md) · [Progress](docs/PROGRESS.md)

## TLS monitoring

Run the worker with an approved HTTPS monitor to see its certificate expiry and receive 30-, 7-, and 1-day warnings. See [TLS certificate monitoring](docs/TLS_MONITORING.md).
