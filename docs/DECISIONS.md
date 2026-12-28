# APIWatch decisions

## Account email and recovery

The email address remains read-only. Verified users own authentication profiles by immutable ID. Email matching is limited to the explicitly approved offline importer.

Account recovery uses a random token with a stored digest and a 30-minute expiry. SMTP runs after the recovery response and is separate from incident email retries. A failed delivery leaves the account usable and a new link can be requested after the one-minute cooldown. Reuse of an issued link is prevented by clearing the digest during the password update.

| Decision | Reason and trade-off |
| --- | --- |
| Keep the Phase 0 health route independent | The app can demonstrate API liveness even during persistence configuration or an outage. Database-dependent operations return a separate error. |
| Use PostgreSQL, with a portable local option | PostgreSQL supplies row locks and partial indexes. An optional project-local package enables Windows validation without installing a service. SQLite fixtures cover fast regression tests. |
| Keep API and worker in one codebase | Shared models and rules fit the project scope. A separate worker lets checks continue independent of browser and API use. |
| Use Argon2id and one-hour JWTs | An established password hasher protects credentials. Signed bearer tokens keep local authentication small. Sign-out clears the browser session and issued tokens remain valid until expiration. |
| Use exact configurable public URLs | Exact matching, public DNS validation, numeric-address pinning, TLS hostname checks, and disabled redirects protect the worker from unintended destinations. User info, custom ports, and query strings are excluded from the approved base URL. |
| Use separate write-method approval and server-managed references | POST, PUT, and PATCH require an operator approval on each test URL. Credentials are resolved for an exact HTTPS endpoint and owner. Headers, params, JSON fields, and assertions cannot carry configured secret values. Response bodies are inspected in memory only when needed. |
| Use a bounded polling worker | At most four concurrent checks by default and a 30-second request ceiling protect capacity. Slow or offline workers count earlier missed slots and check the latest slot instead of replaying all slots. |
| Persist opening and recovery alerts | Both channels use the same incident event. Superseding a degradation or archiving a monitor closes its incident without claiming recovery. |
| Keep thresholds and history predictable | Store streak counters on monitors. Pausing skips scheduling. Resume or substantive config edits reset streaks and schedule a fresh sample. Default check retention is 90 days. |
| Prefer explicit providers | SMTP uses STARTTLS and up to three retries after the first attempt. Gemini chooses vetted actions and emphasis from aggregate-only data. The app renders recorded facts from its database. |
| Keep a same-origin development UI | Vite proxies API requests. The app stores its short-lived access token in session storage. Hosted deployment still needs HTTPS, a trusted reverse proxy, and an assessment of session and rate-limit requirements. |

## TLS monitoring

Use the existing verified HTTP connection for certificate observations and reuse the incident notification queue. Track the observed hostname and expiry rather than adding a second network probe.

## API document import

Start with OpenAPI and Swagger JSON because their structured operations can be read without uploading client documents or loading remote references. Review parameters, authentication, and request data in the monitor editor before saving.

## Protected API monitoring decisions

- Adopted the approved exception to environment-only client secrets. Keep an independent 32-byte AES-GCM key outside PostgreSQL. Monitor rows contain references. Bind each encrypted value to its purpose, owner, profile ID, kind, destination, method set and version. Use cryptography for authenticated encryption.
- Keep anonymous monitoring available, require a fresh inbox claim before protected workflows and give legacy monitors no automatic access. Old sessions cannot inherit verified permissions.
- Keep the modular monolith. Coordinate renewals with short PostgreSQL transactions and a recoverable lease. Reacquire grants instead of storing long-lived provider refresh tokens. Never retry a monitored write. No Redis or additional service is needed.
- Maintain the completed-check uptime denominator. Display identity failures independently. Operator endpoint approval and method policy apply before any outbound exchange. DNS proof remains deferred.
