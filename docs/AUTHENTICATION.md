# Authentication Profiles

A client signs into APIWatch to manage monitors. The APIWatch session identifies the user. The worker uses a separate credential for the monitored service. Never put an APIWatch session token into a monitor.

## Operator setup

1. Use a dedicated, restricted PostgreSQL account. Back up application data before upgrading. Stop the old API and worker first. An old worker still has the legacy email-based policy in memory. From the repository root install the pinned packages in your virtual environment.
2. Supply one independent 32-byte random AES key, encoded with standard Base64, to both processes. Keep it outside PostgreSQL and source control. In a hosted deployment use the hosting secret manager. For a local ignored .env run the initializer below once. Keep a private key backup. If generation is blocked, check the file is ignored, contains no duplicate or blank key assignment and uses a supported key version. Never regenerate the key on each boot.
3. Configure the public browser origin and SMTP with STARTTLS. Use HTTPS outside loopback, direct SPA fallback on /verify-email and /reset-password, no request-body or header logging, no third-party analytics on account pages, and no production browser traces. Use a trusted proxy with correctly restricted forwarded headers and outbound network policy.
4. Approve only exact safe resource URLs. Approve login endpoints separately, on HTTPS only. The server rejects a login URL also listed as a monitored resource. Approve the exact write method for every resource write and every token endpoint POST, PUT or PATCH. No wildcards, implicit hosts or redirects. Treat operator approval as deployment-wide authorization for all verified clients to configure their own credentials for that resource. Only approve services whose clients are entitled to use them.
5. Upgrade the database once, start the API and scheduler with the same settings, then start React. Use separate terminals. Start the project database first if applicable. Never point verification at the application database.

~~~powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m scripts.initialize_profile_key
.\.venv\Scripts\python.exe -m scripts.local_postgres
~~~

In the API terminal, use the generated database settings for the project-local cluster. For a hosted database omit the APIWATCH_ENV_FILE assignments.

~~~powershell
$env:APIWATCH_ENV_FILE = '.local/postgres/.env'
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m alembic current
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --no-proxy-headers
~~~

In the worker terminal run:

~~~powershell
$env:APIWATCH_ENV_FILE = '.local/postgres/.env'
.\.venv\Scripts\python.exe -m backend.worker
~~~

For React use a third terminal. Install dependencies with npm.cmd --prefix frontend ci on a fresh checkout.

~~~powershell
npm.cmd --prefix frontend run dev
~~~

### Operator variables

These are illustrations using reserved domains. Replace them with approved fixtures. Avoid public echo sites and real customer credentials in tests.

~~~dotenv
APIWATCH_PUBLIC_APP_ORIGIN=http://127.0.0.1:5173
APIWATCH_SMTP_HOST=smtp.example.com
APIWATCH_SMTP_PORT=587
APIWATCH_SMTP_FROM=watch@example.com
APIWATCH_SMTP_USERNAME=
APIWATCH_SMTP_PASSWORD=
# APIWATCH_PROFILE_KEY=<base64 representation of 32 random bytes>
APIWATCH_PROFILE_KEY_VERSION=1
APIWATCH_APPROVED_URLS=["https://api.example.com/orders"]
APIWATCH_APPROVED_AUTH_URLS=["https://identity.example.com/token"]
APIWATCH_APPROVED_WRITE_METHODS={"https://identity.example.com/token":["POST"]}
~~~

Keep the existing database URL and JWT secret. Restart API and worker after operator policy or key changes. Profile changes through the browser need no restart. Without a key or with the wrong version protected operations fail closed. Check approval lists before retrying. Login and ordinary monitors remain available if recovery mail is unavailable. Clients cannot verify by receiving a generic HTTP acknowledgement alone.

## Walkthrough with a controlled service

1. Register a test user and sign in. Open Authentication Profiles in the sidebar or use the verification link on the sign-in page. Request verification. Open the email fragment link within 30 minutes. Choose a new password and sign in again. Verification revokes older sessions. If someone already registered the address, start from the sign-in page using the same inbox.
2. Select New profile. Use a public label such as Orders reader. Enter the exact approved HTTPS resource URL, select GET and choose a credential type. Use only synthetic test material with a controlled service. Password fields are write-only. Save and inspect the profile list. Only metadata should appear.
3. Choose Test Authentication. It sends HEAD when allowed or GET otherwise. A provider login may first run. Write-only resource profiles refuse the probe before login. A 2xx indicates that the endpoint accepted the request. A public endpoint could also accept a request without authentication. Verify with a fixture that checks the expected header and rejects a missing one.
4. In Monitors choose Add monitor. Enter the matching URL and method. In Authorization select the same kind and the saved profile. Save, reopen Edit, and confirm selection. The form sends an opaque credentialRef. Changing the URL or method must still pass the server policy.
5. Use Edit and rotate to replace credentials, change the name or adjust methods. Supply all private fields again. The type and resource URL are fixed. Existing monitors use the new revision at their next check. To change the target or kind, create a replacement profile.
6. Revoke a test profile. The secret and cached token become unavailable. Existing checks report an authentication problem. Pause, replace or archive affected monitors. Revocation is final. Revoke at the external provider as well if the underlying credential has been compromised.
7. Compare check history with Authentication failures in monitor details. A rejected login must never be shown as a successful target check. A failing provider must not open a DOWN incident or send a false recovery.
8. Use a different verified user. The first user's profile must be absent from the list. Attempts to fetch, replace, probe or revoke it return 404. Linking it to another user's monitor fails before DNS.

### Example settings

| Choice | Inputs | Worker behavior |
| --- | --- | --- |
| Bearer | Token only, without the Bearer prefix | Sends Authorization with Bearer. Replace manually if expired. |
| Basic | Service username and password | Sends HTTP Basic over HTTPS. Base64 alone offers no secrecy. |
| API key | Key plus header name, default X-API-Key | Sets one permitted header. Transport, cookie and conflicting headers are rejected. |
| Dynamic | Approved login URL, method, private JSON headers and JSON payload, token and expiry paths | Fetches and sends the extracted bearer value. GET uses headers only. |
| OAuth 2.0 | Approved token URL, client ID, client secret, optional scope and fallback lifetime | Uses POST, client_secret_basic and form-encoded client_credentials. Requires a Bearer token response. |

For a dummy dynamic login set POST, headers to {"X-Workshop":"sample"}, payload to {"username":"demo","password":"only-a-fixture"}, token path to data.token and expiry path to data.seconds. A provider returning {"data":{"token":"demo-only","seconds":300}} can be used for a controlled test. The login fields go only to the approved provider. Dotted paths support object properties and numeric list indexes. Lifetimes are durations in seconds. If no expiry is returned, configure a conservative lifetime limit. The provider limit is capped at 24 hours. Interactive browser consent, cookies, arbitrary scripts and long-lived refresh-token storage are outside these two flows.

## HTTP and database contracts

| Route | Contract |
| --- | --- |
| POST /api/auth/request-verification | Email in JSON. Same 202 for ineligible, unknown and throttled addresses. |
| POST /api/auth/verify-email | One-use token and fresh password. 204 signs out old sessions. GET /api/auth/me includes email_verified_at. |
| POST /api/auth-profiles | Verified owner supplies name, kind, URL, methods and type-specific fields. 201 returns metadata only. |
| GET /api/auth-profiles and GET /api/auth-profiles/{id} | Owner-scoped summaries, with revocation timestamp and revision. |
| PUT /api/auth-profiles/{id} | Replace the full configuration and invalidate cached grants. |
| DELETE /api/auth-profiles/{id} | Revoke and clear encrypted material, retain references and history. |
| POST /api/auth-profiles/{id}/test | Return ok, message and optional HTTP status. No upstream body, cookies, headers or secret fields. |
| Monitor POST and PATCH | Set requestConfig.authorization to {"kind":"bearer","credentialRef":"<opaque profile ID>"}. Choose none to detach. |
| GET /api/monitors/{id}/metrics | authenticationFailures counts authentication-related results inside the selected window. |

Use the [generated API contract](apiwatch-openapi.json) for exact request shapes. All profile calls require an APIWatch bearer session. Profile inputs use snake_case and monitor fields use camelCase. Send credentials only in the private HTTPS request body. Do not put secrets into names, URLs, custom monitor headers, query parameters, inline JSON, assertions or exported examples. The original caller necessarily types its input. APIWatch never sends stored secrets back for editing.

Alembic 0005 adds email verification state and single-use digests. 0006 creates auth_profiles and nullable monitors.auth_profile_id. An owner/profile composite foreign key rejects foreign bindings. 0007 adds encrypted grant bytes, renewal time and lease metadata. No migration imports email-bound values or drops existing application data on upgrade. Back up keys separately. Profile revision and vault key version serve different purposes. Editing a profile replaces its credentials. A master-key change requires an operator-coordinated re-encryption or replacement of every profile before retiring the old key. This release reads one active key version at a time.

## Explicit legacy migration

Stop old workers, apply the revisions and remove legacy configuration from ordinary API and worker environments. Keep an isolated private operator copy for import. Monitor references without an approved binding report auth_migration_required. Check that the account owner has claimed the inbox, inspect each monitor configuration with the client, and independently verify authorization with the operator. A matching email is a consistency check only. Use the following example only after reviewing the IDs.

~~~powershell
.\.venv\Scripts\python.exe -m scripts.import_credentials --owner-id 42 --reference qa-probe --monitor-ids 15 16 --approve
~~~

The operator process needs the old APIWATCH_MONITOR_CREDENTIALS mapping, the new vault key, database settings and approvals. The importer locks the selected account and monitors, checks ownership, old reference, exact URL, kind and method, and writes all chosen bindings atomically. It never approves other monitors. No secrets appear in the command. Replace or revoke legacy upstream secrets separately after validating the migration. If approval is unavailable, create a fresh verified profile and explicitly select it in each reviewed monitor. Never auto-bind an unverified registration.

## How to explain the lifecycle

A password hash answers ?does this password match?? A monitor credential has to be usable later, so the operator keeps one separate vault key and the database stores authenticated ciphertext. Think of the profile ID as a library card number. The server still checks who owns the card, what it may access and whether it is active.

1. A verification email proves control of a mailbox. A fresh password and session version change prevent a prior registrant from keeping access. Email verification grants no control over a client's domain.
2. The client approves a label within the operator's allowed destinations. FastAPI stores the sealed configuration. The monitor references its ID. A database ownership constraint protects the binding even when an application path is wrong.
3. At check time the worker locks the due monitor and checks owner ID, verification, profile revision, exact URL, method, type and policy. The APIWatch session stays inside APIWatch.
4. Static credentials go directly into the approved HTTPS request. Dynamic providers resolve and pin the approved login host, preserve TLS SNI, disable redirects and environment proxies, bound response size to 32 KiB, and parse a numeric lifetime and a safe bearer value. Both login and resource use the existing public-IP policy. A lost approval blocks cached use too.
5. A renewal leader publishes an encrypted token and an early renewal time. Other workers wait within their check deadline. The PostgreSQL lease expires after 35 seconds if the leader crashes. Failed logins have a short cooldown. Grant renewal repeats the approved exchange. APIWatch does not store a provider refresh token.
6. A dynamic unexpected 401 permits one reauthentication and one retry only for GET or HEAD. No automatic resource replay for POST, PUT or PATCH. A 403 indicates denied permission and does not trigger renewal. A deliberately expected 401 remains an expected status.
7. Completed authentication failures count in sampled uptime and reset the failure streak. Token-provider errors have no monitored-target status code. Raw login results, credentials and access tokens stay out of check rows, alert bodies and AI summaries.

## Verification and limits

Run the isolated verification commands from the README. The suite covers mailbox claim and replay, worker and database isolation, tampering, missing keys, ownership, endpoint restrictions, redaction, rotation, revocation, TLS and DNS policy, provider failures, cache reuse and concurrent renewal. Controlled Playwright tests use a test-only inbox, fixture secrets and fake server settings. Never run the test mail service in production. Avoid collecting browser traces with real secrets.

Manual approvals are installation-wide. Only approve controlled, non-echoing endpoints. Application encryption protects stored values against database-only disclosure. An operator with process access and the key can decrypt them. Use HTTPS for client traffic, separate deployment keys, least-privilege database access, restricted backups, secure request logging and outbound firewall policy. Revocation blocks future use. Requests already in flight can finish. Live SMTP, third-party provider interoperability and production load require deployment-specific checks. No DNS ownership proof was implemented.
