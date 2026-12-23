# APIWatch learning log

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
