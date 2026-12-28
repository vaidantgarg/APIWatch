# APIWatch project requirements

The [APIWatch project proposal](APIWatch_Project_Proposal.docx) is the business requirements source. APIWatch is a learning project for developers, QA engineers, and small teams that need a central view of HTTP API availability, response times, incidents, and alerts. Active monitoring samples endpoints at scheduled times. An outage between samples can go undetected.

## Accounts and monitors

- Register with name, unique email, and password. Store a password hash and require authentication and ownership checks for private operations. Users manage their own data.
- Let signed-in users edit their own name and change passwords by supplying the current password. Keep email read-only for login, verification and notifications. Bind profiles to permanent account IDs.
- Offer email recovery using the same response for known and unknown accounts. Use an expiring, single-use reset token and revoke existing sessions on password change or reset. Email recovery requires a trusted frontend origin and configured SMTP.
- Create, edit, pause, resume, and archive GET monitors. Each monitor has a name, URL, and a 1-, 5-, or 15-minute interval. Defaults are HTTP 200, a 5-second timeout, and a 1,000 ms latency threshold. Validate URL, status, interval, and timeout. The timeout must be shorter than the interval.
- New monitors start in UNKNOWN. Paused monitors skip scheduled checks. A successful monitor creation returns HTTP 201. The proposal allows 400 or 422 for invalid input, specifies 401 for unauthenticated access, and uses 404 for missing or inaccessible resources.

## Scheduled checks and analytics

- Use bounded concurrency and timeouts. Store the UTC check timestamp, HTTP status when available, duration in milliseconds, and failure reason. DNS, connection, and timeout failures count as unsuccessful. Exclude response bodies from storage.
- Prevent overlapping checks per monitor and duplicate results per monitor and scheduled time. Record missed checks separately. Index results by monitor and timestamp and support configurable check retention.
- Show monitor totals and UP, DOWN, DEGRADED, UNKNOWN, and PAUSED states. Provide paginated history, date-range reporting, and response-time charts.
- Calculate uptime as successful checks divided by completed checks, multiplied by 100. Display N/A when there are zero completed checks. Calculate average latency using successful checks only.

## Incidents and alerts

- Open a DOWN incident after two consecutive failed checks. Resolve it on the next successful check.
- Open a latency incident after three consecutive successful checks above the configured latency threshold. Resolve it on a successful check at or below the threshold.
- DOWN takes precedence over DEGRADED. Close an open latency incident as superseded when a DOWN incident opens. Allow at most one open incident per monitor and incident type.
- Create an alert for each opening and recovery, rather than for each failure. Support in-app and email alerts. Persist notifications before delivery and retry failed email deliveries up to three times. Keep delivery channels replaceable.

## Monitoring security and AI

- Monitor authorized public HTTP/HTTPS targets. Block private, loopback, link-local, and metadata addresses, including IPv6 equivalents. Validate resolved addresses at connection time and disable redirects initially. Restrict outbound access and use an allowlist for the workshop demo.
- Apply per-user monitor limits and request rate limits. Keep secrets out of URLs and logs.
- Use Gemini or Groq behind a provider abstraction. Generate a short summary and investigation suggestions from aggregated status, failure, uptime, and latency data. Keep credentials, tokens, and response bodies out of provider requests. Treat suggestions as hypotheses. Monitoring and incident rules continue independently of AI availability.

## MVP operating defaults

- The API uses 422 for invalid inputs, 401 for invalid or expired credentials, 409 for duplicates and quota conflicts, and 404 for inaccessible resources. Access tokens last one hour. Each account may have 20 active monitors by default.
- Timeouts accept 1–30,000 ms. The approved list contains exact URLs on default HTTP/HTTPS ports, without credentials, query strings, or fragments. Real checks require the operator's approved targets.
- The worker records earlier missed slots as separate counts and samples the latest due slot. Uptime and failure rate count completed checks. Minimum, maximum, and average latency use successful checks only. Check retention defaults to 90 days.
- Use two-minute email retry delays. Superseding a latency incident closes it without a recovery alert. Account registration and monitoring continue when email or Gemini are unconfigured.
- Gemini receives only aggregate statistics, incident type, and resolution. APIWatch renders exact recorded values and permits only preapproved investigation actions in the resulting summary.
- Changes to the proposal's incident thresholds require mentor approval.

## Approved configurable-request enhancement

The original scope starts with GET monitoring. The enhancement adds HEAD, optional headers and query parameters, JSON payloads on POST/PUT/PATCH, credential references, and simple response assertions. Write methods require a separate approval for each exact test URL and method. Operators should approve only endpoints with safe test semantics.

- Store the base URL separately from query parameters. Keep request credential values in server-managed references bound to a specific account and exact HTTPS URL. Reject credential-shaped field names and configured secret values in inline request data.
- Do not retain raw response data. Evaluate JSON field existence, equality, and substring assertions against up to 64 KiB of uncompressed response bytes. JSON paths support object names and numeric list positions, up to eight parts. All configured assertions must pass.
- Bound the encoded query to 2 KiB, custom headers to 8 KiB, and JSON request body and comparison values to 16 KiB each. HEAD uses status checking. GET and HEAD have no request body.
- Continue opening downtime after two consecutive unexpected-status or network failures. Unexpected 401/403, configuration errors, blocked targets, and assertion or response-limit failures are recorded as failed checks and break the incident streak. An existing incident recovers on a successful check.
- Support controlled token acquisition and OAuth Client Credentials through authentication profiles. General multi-step sequences, interactive OAuth, scripts and uploads remain deferred.

## TLS monitoring

Show the last verified certificate expiry for approved HTTPS monitors. Send one in-app and email warning per observed certificate expiry and warning threshold. Upcoming expiry does not change HTTP uptime.

## API document import

Allow authenticated users to preview operations in an OpenAPI 3 or Swagger 2.0 JSON file and prefill a monitor with the operation title, method, URL, and an explicit success status when available. Creating a monitor still requires the normal endpoint approval, validation, and ownership checks.

## Approved protected monitoring

- Keep registration and unprotected checks available without SMTP. Permit protected checks and profile management only after a single-use, expiring inbox claim with a new password and session invalidation. Existing accounts require proof too.
- Provide private profiles for static Bearer, Basic, header API keys, JSON bearer acquisition and OAuth Client Credentials. Allow verified owners to create, inspect metadata, replace secrets, test, select and revoke profiles. Store encrypted credentials and grants. Only masked entry fields receive new secret input. Exclude saved values from all client responses, logs, raw history, AI and alerts.
- Validate the permanent owner ID, profile ID, type, allowed methods, exact approved HTTPS resource and independent approved login policy at save, active edit, resume, test and execution. Legacy references stay blocked pending verification and operator approval of specific monitor IDs. Fail closed on permission or vault failure.
- Preserve DNS address checks, TLS verification and no redirects. Share expiring grants between workers, limit refresh attempts and never automatically replay monitored writes. Record authentication errors separately, include completed failures in historical uptime and retain existing incident thresholds.
- Domain ownership verification is a later onboarding feature. Manual exact endpoint approval remains authoritative. See [authentication lifecycle](AUTHENTICATION.md).
