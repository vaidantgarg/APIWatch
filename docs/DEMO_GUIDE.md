# APIWatch demonstration guide

## Prerequisites

Use a Windows PowerShell terminal at `C:\L&C APIWatch`, Python with pip, Node.js, npm, and a browser. The project has a verified PostgreSQL 18.6 portable path. Use an existing PostgreSQL service if one is available.

```powershell
if (-not (Test-Path .venv)) { python -m venv .venv }
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
npm.cmd --prefix frontend ci
```

## Start the application with PostgreSQL

For the portable database, run these commands in the first terminal.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-local-db.txt
.\.venv\Scripts\python.exe -m scripts.local_postgres
```

Alternatively, on an existing development PostgreSQL service, connect as the database administrator to the `postgres` database. Enter the following in `psql` for a fresh database. The password command prompts you to choose the application's password.

```sql
CREATE ROLE apiwatch LOGIN;
\password apiwatch
CREATE DATABASE apiwatch OWNER apiwatch;
```

For the service option, create a private `.env` from `.env.example` and fill in the database URL and a random JWT signing secret. For the portable option, leave the generated file in `.local/postgres`. Put optional settings such as approved URLs in the root `.env`.

Run each block in a separate terminal. Use the environment-file line only for the portable database.

```powershell
$env:APIWATCH_ENV_FILE = '.local/postgres/.env'
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m alembic current
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --no-proxy-headers
```

```powershell
$env:APIWATCH_ENV_FILE = '.local/postgres/.env'
.\.venv\Scripts\python.exe -m backend.worker
```

```powershell
npm.cmd --prefix frontend run dev
```

Open [the frontend](http://127.0.0.1:5173), [API docs](http://127.0.0.1:8000/docs), and [health](http://127.0.0.1:8000/health). Register a test account. With an authorized real target available, add the exact URL to the allowlist, restart the API and worker, and create a one-minute monitor to see scheduled results.

## Repeatable controlled failure and recovery

Use the automated sequence below to demonstrate the critical workflow without making outbound calls or changing real target state.

```powershell
$env:PLAYWRIGHT_CHANNEL = 'msedge'
npm.cmd --prefix frontend run test:e2e
```

To test this sequence with PostgreSQL, run the verification command below. It uses a controlled observer and headless Edge. The manual sequence that follows uses the isolated test API and a disposable SQLite database by default.

```powershell
.\.venv\Scripts\python.exe -m scripts.local_postgres --verify --browser
```

For a manual live walkthrough in the browser, start the isolated test API and frontend with the commands below. The test scenario endpoint exists only in this test app.

```powershell
.\.venv\Scripts\python.exe -m uvicorn tests.e2e_server:app --host 127.0.0.1 --port 8001
```

```powershell
$env:APIWATCH_API_ORIGIN = 'http://127.0.0.1:8001'
npm.cmd --prefix frontend run dev -- --port 5174 --strictPort
```

1. In the [test frontend](http://127.0.0.1:5174), create a test account and add `https://example.com/health` as a one-minute monitor. The fixture uses this string as an identifier and sends no request to that address.
2. Note the monitor ID from the details URL. Use a separate PowerShell terminal to sign in as the demo account and trigger the test sequence.

```powershell
$demoAccount = Get-Credential -Message 'Enter your controlled demo account email and password'
$demoLogin = @{
    email = $demoAccount.UserName
    password = $demoAccount.GetNetworkCredential().Password
} | ConvertTo-Json
$demoAuth = Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:8001/api/auth/login' -ContentType 'application/json' -Body $demoLogin
$demoMonitor = [int](Read-Host 'Enter the monitor ID')
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8001/api/test-scenario/$demoMonitor" -Headers @{ Authorization = "Bearer $($demoAuth.access_token)" }
```

3. Refresh the monitor detail page. Show four checks in the sequence 200, 500, 500, 200, 50% sampled uptime, and the latency chart.
4. Open **Incidents** and show the one recovered DOWN incident. Generate the controlled summary. In **Notifications**, show an opening and recovery record for each channel. In-app alerts are delivered, and email entries are pending because there is no SMTP sender in this scenario.
5. Demonstrate pause, resume, edit, and archive. Use sign-out to return to login.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| Database unavailable | Check the PostgreSQL terminal, database URL, credentials, and Alembic upgrade. The portable runtime logs are under `.local/postgres`. |
| URL rejected | Match the exact approved URL in `APIWATCH_APPROVED_URLS`. For the controlled test mode, use the exact fixture URL above. |
| Monitor stays UNKNOWN | Verify that the regular worker is running with the same database and allowlist. In the isolated demo, trigger the test scenario. |
| Email pending | Configure STARTTLS SMTP and run the worker. Controlled tests simulate delivery and retries. |
| AI unavailable | Check the approved Gemini credentials and model or use the isolated controlled demo provider. |
| PowerShell blocks npm | Use `npm.cmd`. |
| Edge unavailable | Install the Playwright Chromium browser with the project CLI or set `PLAYWRIGHT_CHANNEL` to a supported browser already installed. |
