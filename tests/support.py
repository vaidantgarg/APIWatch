import os
from pathlib import Path
from uuid import uuid4

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine
from sqlalchemy.engine import URL, make_url
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.schema import CreateSchema

from backend.config import Settings, get_settings
from backend.db import get_db
from backend.main import create_app

SCENARIO_URL = "https://example.com/health"
SCENARIO_OPTIONS = Settings(
    _env_file=None,
    jwt_secret="integration-test-session-key-123456789",
    approved_urls=[SCENARIO_URL],
    approved_write_methods={},
    monitor_credentials={},
    gemini_api_key=None,
    gemini_model="",
)


def new_test_database(sqlite_path: Path | None = None, revision: str = "head"):
    test_url = os.environ.get("APIWATCH_TEST_POSTGRES_URL")
    if test_url:
        # This optional URL must point to a disposable test cluster.
        schema = f"apiwatch_test_{uuid4().hex}"
        initializer = create_engine(test_url)
        with initializer.begin() as connection:
            connection.execute(CreateSchema(schema))
        initializer.dispose()
        url = make_url(test_url).update_query_dict({"options": f"-csearch_path={schema}"})
        engine = create_engine(url)
    elif sqlite_path is not None:
        engine = create_engine(URL.create("sqlite", database=str(sqlite_path)))
    else:
        engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    config = Config("alembic.ini")
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, revision)
    return engine, sessionmaker(engine, expire_on_commit=False)


def test_application(sessions: sessionmaker[Session], settings: Settings = SCENARIO_OPTIONS):
    app = create_app()

    def test_session():
        with sessions() as db:
            yield db

    app.dependency_overrides[get_db] = test_session
    app.dependency_overrides[get_settings] = lambda: settings
    return app
