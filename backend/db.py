from collections.abc import Iterator
from functools import lru_cache
from typing import Annotated

from fastapi import Depends, HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from backend.config import Settings, get_settings

AppSettings = Annotated[Settings, Depends(get_settings)]


@lru_cache
def session_factory(database_url: str) -> sessionmaker[Session]:
    engine = create_engine(database_url, pool_pre_ping=True, hide_parameters=True)
    return sessionmaker(engine, expire_on_commit=False)


def get_db(settings: AppSettings) -> Iterator[Session]:
    try:
        sessions = session_factory(settings.postgres_url())
    except RuntimeError as error:
        raise HTTPException(503, "Database configuration is unavailable.") from error
    with sessions() as session:
        yield session


Database = Annotated[Session, Depends(get_db)]
