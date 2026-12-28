from collections import OrderedDict, deque
from contextlib import asynccontextmanager
from threading import Lock
from time import monotonic

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError

from backend import analytics, auth, insights, monitors, profiles
from backend.account_security import warn_if_recovery_disabled
from backend.config import get_settings

RATE_WINDOW_SECONDS = 60
RATE_KEY_LIMIT = 10_000


@asynccontextmanager
async def lifespan(app: FastAPI):
    if auth.account_mailer not in app.dependency_overrides:
        settings_provider = app.dependency_overrides.get(get_settings, get_settings)
        warn_if_recovery_disabled(settings_provider())
    yield


def create_app() -> FastAPI:
    app = FastAPI(title="APIWatch", lifespan=lifespan)
    rate_buckets: OrderedDict[tuple[str, str], deque[float]] = OrderedDict()
    rate_lock = Lock()

    @app.middleware("http")
    async def rate_limit(request: Request, call_next):
        path = request.url.path
        if path.startswith("/api/"):
            category, limit = "api", 120
            if path.startswith("/api/auth/") and request.method == "POST":
                category, limit = "auth", 12
            elif path.startswith("/api/auth-profiles/") and path.endswith("/test"):
                category, limit = "profile-test", 6
            elif path.endswith("/insights"):
                category, limit = "insights", 6
            key = (request.client.host if request.client else "unknown", category)
            now = monotonic()
            with rate_lock:
                bucket = rate_buckets.setdefault(key, deque())
                rate_buckets.move_to_end(key)
                if len(rate_buckets) > RATE_KEY_LIMIT:
                    rate_buckets.popitem(last=False)
                while bucket and bucket[0] <= now - RATE_WINDOW_SECONDS:
                    bucket.popleft()
                limited = len(bucket) >= limit
                if not limited:
                    bucket.append(now)
            if limited:
                return JSONResponse({"detail": "Too many requests. Try again shortly."}, 429)
        return await call_next(request)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request: Request, error: RequestValidationError) -> JSONResponse:
        if _request.url.path.startswith("/api/auth-profiles"):
            return JSONResponse({"detail": "Invalid authentication profile fields."}, 422)
        details = [{"loc": issue["loc"], "msg": issue["msg"]} for issue in error.errors()]
        return JSONResponse({"detail": details}, 422)

    @app.exception_handler(OperationalError)
    async def database_unavailable(_request: Request, _error: OperationalError) -> JSONResponse:
        return JSONResponse({"detail": "Database is unavailable."}, 503)

    @app.get("/health")
    def get_health() -> dict[str, str]:
        """Report that the API process can serve requests."""
        return {"status": "ok"}

    for router in (auth.router, profiles.router, monitors.router, analytics.router, insights.router):
        app.include_router(router)
    return app


app = create_app()
