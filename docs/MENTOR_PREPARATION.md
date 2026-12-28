# APIWatch mentor preparation

## Opening explanation

APIWatch helps small engineering teams see when their APIs are unavailable or slow. The React dashboard manages approved monitors and displays historical results. A dedicated Python worker samples endpoints and applies deterministic incident rules. PostgreSQL keeps check history, incidents, and notifications consistent. An optional AI summary helps interpret recorded data and suggest investigation steps.

I supplied the proposal, acceptance criteria, stack, and security constraints. Codex generated and reviewed implementation increments and ran the automated checks. I can demonstrate and explain individual flows once I have independently practiced them.

### Implementation challenges

- Phase 0 exposed a FastAPI test-adapter deprecation with the installed HTTPX version. Direct HTTPX ASGI transport retained the HTTP contract tests.
- PostgreSQL was absent from the machine. A portable project-local instance enabled migration and real lock verification without a Windows service installation.
- The Windows path contains an ampersand. npm's generated command wrappers misread it. Calling the local Node entry points fixed the path issue.
- Worker restart and overlap risks required both application scheduling rules and database protection. Worker transactions use row locks, and the schema enforces unique scheduled slots.
- Gemini may produce unsupported claims. It receives aggregates and returns validated choices. APIWatch renders factual numbers from recorded data.

### Demo sequence

Show `/health` and Swagger, then use the controlled [demo guide](DEMO_GUIDE.md) to register, create a monitor, record the 200/500/500/200 sequence, display the recovered incident and alerts, and generate the simulated summary. Explain which checks used PostgreSQL and which external calls used test doubles.

### Clean Code example from monitor metrics

In [backend/analytics.py](../backend/analytics.py), each result from the metrics query has a name, including completed checks, successful checks, and average latency in milliseconds. The response reads these results by name so you can trace each dashboard metric back to its SQL calculation.

The [integration test](../tests/test_mvp_api.py) uses five checks. Two succeed with latencies of 80 and 120 ms. Three fail with longer latencies. All five count toward uptime, producing 40%, and the two successful checks produce a 100 ms average. The test also checks that an empty window returns zero completed checks and null percentages and latency.

## Potential questions

| Question | Answer |
| --- | --- |
| 1. What problem does the app solve? | It automates repeated API checks and helps teams see failures, degraded performance, and recovery. |
| 2. Who uses it? | Developers, QA engineers, and small engineering teams that manage HTTP endpoints. |
| 3. What is active monitoring? | The worker sends requests at scheduled times and records what it observes. |
| 4. What does a status pill report? | The current rule-derived monitor state, which can be UP, DOWN, DEGRADED, UNKNOWN, or PAUSED. |
| 5. What does APIWatch liveness mean? | The API process can respond to a request. Database operations have their own availability path. |
| 6. Why FastAPI? | It provides typed request validation, documented REST routes, and simple dependency injection. |
| 7. What does Uvicorn do? | It listens for network requests and passes them to FastAPI over ASGI. |
| 8. Why React and TypeScript? | Components organize the UI and types catch many mistakes at the API boundary during development. |
| 9. What does Vite do? | It serves the frontend in development, proxies API calls, and builds the deployable frontend files. |
| 10. What is a modular monolith? | It is one codebase organized into focused modules with shared database and deployment boundaries. |
| 11. Why a separate worker? | Scheduling and outbound checks can continue when no one uses the web app. |
| 12. Why PostgreSQL? | It provides transactional persistence, row locks for concurrent work, and indexes that enforce uniqueness. |
| 13. What is SQLAlchemy's role? | It maps Python objects to tables and manages queries and database sessions. |
| 14. What does Alembic add? | It stores ordered, version-controlled schema migrations and records the applied revision. |
| 15. How are the tables related? | Users own monitors, monitors have checks and incidents, and notifications reference incidents and owners. |
| 16. Why store a password hash? | The login flow can verify a password without storing the original password. Argon2id makes large-scale guessing more expensive. |
| 17. How does login work? | Verify the password, issue a signed one-hour token, and validate the token and account on private requests. |
| 18. How does ownership work? | The logged-in user ID is part of private SQL queries. An inaccessible monitor returns 404. |
| 19. Why can an archived monitor still have history? | Archive stops scheduling and editing while retained results remain readable by the owner. |
| 20. How do you prevent overlapping checks? | A PostgreSQL transaction row-locks one monitor. Other workers skip locked rows. |
| 21. How do you prevent duplicate data? | Unique database constraints protect monitor-scheduled-time pairs, open incident types, and notification events. |
| 22. What happens to missed checks? | Earlier slots are recorded as a missed group and the worker samples the latest due slot. |
| 23. How is uptime calculated? | It is successful completed checks divided by all completed checks. Zero completed checks display N/A. |
| 24. What counts as a successful check? | An approved target responds with the configured expected HTTP status. High latency can still degrade performance. |
| 25. How does a DOWN incident start and recover? | Two consecutive failed checks open it. The next successful check resolves it. |
| 26. What is the slow-check rule? | Three consecutive successful checks above the latency threshold open degradation. A successful check at or below it resolves it. |
| 27. What happens when DOWN supersedes DEGRADED? | The degradation closes as superseded and the DOWN incident opens. An actual recovery determines its recovery alert. |
| 28. How are alerts retried? | They are persisted first. The email worker records an attempt and allows three retries after the initial failure. |
| 29. How does the worker reduce SSRF risk? | It accepts exact approved URLs, checks resolved addresses, pins a public address, and disables redirects and proxy use. |
| 30. What information reaches AI? | Aggregated status counts, uptime, latency, incident type, and resolution. APIWatch formats exact values from its database. |
| 31. What happens if Gemini is unavailable? | The summary request returns a clear temporary error. Deterministic checks, incidents, and alerts continue. |
| 32. What did automated testing cover? | API validation, ownership, worker logic, PostgreSQL concurrency, notification retry behavior, provider boundaries, and a Playwright user workflow. |
| 33. How did AI assist development? | Codex implemented and tested the scoped requirements. I can independently inspect the code, rerun verification, and explain decisions in my own words. |
| 34. What limitation does sampling impose? | Brief outages can occur between scheduled checks. The percentage describes observations in the selected window. |
| 35. What remains for a real integrations demo? | Provide an authorized public target and optional approved SMTP and Gemini credentials, then confirm the real network, email, and AI paths. |

## Authentication demonstration

Use the [controlled walkthrough](AUTHENTICATION.md). Show the account claim, a write-only profile, its opaque monitor binding, the one-renewal PostgreSQL test and a provider failure that lowers sampled uptime without opening a false downtime incident. Ask the learner to explain why the client login token and an APIWatch session token serve different recipients. Understanding awaits demonstration.
