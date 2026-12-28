# APIWatch repository guidance

## Product and architecture

- Build active API monitoring and incident alerting for a learning project. Use [the project requirements](docs/PROJECT_REQUIREMENTS.md) and the linked proposal as the business baseline. Surface conflicts before implementation.
- Use Python, FastAPI, React with TypeScript, PostgreSQL, SQLAlchemy, APScheduler, HTTPX, pytest, Playwright, and Git. Use Pydantic and Alembic as planned. Decide between Gemini and Groq and select an email transport when their phases begin.
- Keep a layered modular monolith with a dedicated background worker when checks are introduced. Route handlers own HTTP concerns, services own business rules, and data access owns persistence and transactions. Keep external HTTP, notifications, and AI behind focused interfaces where needed.
- Defer infrastructure until an approved milestone needs it. Leave Redis, RabbitMQ, microservices, and Kubernetes outside initial scope.

## Code, tests, and security

- Use descriptive names, focused functions, explicit dependencies where they simplify testing, and clear error handling. Introduce abstractions to solve concrete problems.
- Use the [Clean Code guide](docs/CLEAN_CODE.md) to review one module at a time and explain how the changes preserve behavior.
- Add relevant unit and integration tests with each feature. Cover success, negative, boundary, and failure cases as applicable. Use controlled data and test doubles for external services. Use Playwright for key browser workflows once a UI exists.
- Keep secrets in environment variables and provide safe examples when configuration is introduced. Ignore local secrets and virtual environments. Validate input, enforce resource ownership, and address SSRF before enabling outbound monitoring. Use approved public targets and keep confidential data out of AI requests and logs.

## Development and teaching

- Implement and verify the authorized MVP in dependency order. Use the `guided-development` skill, give concise milestone updates, and continue after verification. Record implementation explanations for later study.
- Keep the README, requirements, plan, architecture, decisions, progress, and learning log synchronized with the work. Record actual results and wait for the learner's confirmation before marking personal understanding.
- Review Git status, changes, test results, and secret exposure before suggesting a focused commit message.
- Get explicit approval before system software installation, administrator privileges, major stack changes, paid services, destructive database or Git operations, deleting user files, exposing secrets, or pushing. Continue independent work if an external dependency is unavailable.

## Code review

Use the repository's guided-development skill for every code change and review. Apply the chapter 1?10 checklist in [Clean Code](docs/CLEAN_CODE.md) to each changed module and its tests. Record the scope, findings, preserved behavior and verification in the PR. For repository-wide reviews track pending files explicitly.
