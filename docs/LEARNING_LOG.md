# APIWatch learning log

## Account self-service

Review how updating a password and incrementing the session version in the same transaction prevents two simultaneous resets from both succeeding. Trace how the browser receives a reset link and passes its token to the API without putting it in a request URL. Learner confirmation is pending.

| Concept explained in Phase 0 | Example and related files |
| --- | --- |
| Virtual environment and dependency manifests | `.venv` gives APIWatch its own interpreter entry point and package directory. `requirements-dev.txt` includes the runtime dependencies and adds HTTPX and pytest. |
| Application, server, and route | Uvicorn accepts HTTP requests and calls the FastAPI application. In `backend/main.py`, the decorator maps `GET /health` to `get_health()`, whose Python dictionary becomes JSON. |
| OpenAPI and Swagger UI | `/openapi.json` describes the API in a machine-readable format. `/docs` presents a UI for viewing and trying that contract. |
| HTTP contract test | `tests/test_health.py` sends GET and POST through HTTPX's ASGI transport, which calls FastAPI in the test process. `asyncio.run()` runs the asynchronous client request from a regular pytest function. The tests assert 200 with the expected response and 405 for the unsupported method. |
| Git baseline | `git init` creates repository metadata. `git status` shows what Git sees, and `.gitignore` keeps the local virtual environment and caches out of normal staging. |

## MVP concepts introduced in the code

| Concept | Where to study it |
| --- | --- |
| ORM, relational constraints, and migrations | Compare `backend/models.py` to `migrations/versions/0001_create_apiwatch_schema.py`, then inspect the revision with Alembic. |
| Password hashes, JWT claims, and ownership | Trace `register()`, `login()`, and `current_user()` in `backend/auth.py`, then read `owned_monitor()`. |
| Scheduling, transactions, and row locks | Follow `check_monitor()` and run the PostgreSQL contention test in `tests/test_postgres.py`. |
| State transitions and test doubles | Trace `apply_incident_rules()` and the controlled observer sequence in `tests/test_worker.py`. |
| React state and API calls | Follow `MonitorForm` and `useResource()`. Use the browser Network panel to connect a page action to a real API response. |
| Grounding AI results | Compare the mocked Gemini response with the facts rendered by `grounded_summary()` in `backend/insights.py`. |

## Learner confirmation

The configurable monitor enhancement adds three examples to study. Follow `MonitorInput` and `RequestConfig` to see how a saved request is validated, `read_response()` to see how an HTTP request is assembled, and migration `0002` to see how existing rows gain compatible defaults.

Personal understanding and independent verification are pending. Start with the developer guide and reproduce the controlled demo. Explain one backend request and one incident transition in your own words. Record demonstrated understanding here after confirmation.

## TLS monitoring

Review how HTTPS certificate verification differs from the HTTP response status. Trace how a recorded expiry becomes a deduplicated in-app and email warning. Learner confirmation is pending.

## API document import

Trace how an OpenAPI operation becomes a draft monitor before it is sent to the API. Review how a base URL differs from a path template and why a defined endpoint still needs approved test values. Learner confirmation is pending.


## Clean Code review

Trace the reset lifetime from token issuance to the mailbox in [the review](CODE_REVIEW.md). Why does the test choose 17 minutes? Learner confirmation pending.


## Incident lifecycle and boundary tests

A monitor ID survives a target edit. Closing an incident with TARGET_CHANGED preserves its history without reporting a recovery. Compare the rename and replacement assertions in the [review](CODE_REVIEW.md). Explain why the extra pagination row is hidden and why page offsets still advance by 25. Learner confirmation pending.

## Authentication profile study checkpoint

Walk through [protected monitoring](AUTHENTICATION.md). Compare a password hash, which answers a yes/no question, with a credential the worker needs to read. Trace one POST followed by a 401. Explain why it is recorded exactly once and how a new token is obtained at the next scheduled check. Then compare two workers consulting one encrypted cache. Concepts explained. Learner confirmation pending.
