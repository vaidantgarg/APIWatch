from alembic import context
from sqlalchemy.engine import Connection

from backend.config import get_settings
from backend.db import session_factory
from backend.models import Base


def migrate(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()


if context.is_offline_mode():
    context.configure(
        url=get_settings().postgres_url(),
        target_metadata=Base.metadata,
        literal_binds=True,
    )
    with context.begin_transaction():
        context.run_migrations()
elif test_connection := context.config.attributes.get("connection"):
    migrate(test_connection)
else:
    sessions = session_factory(get_settings().postgres_url())
    with sessions.kw["bind"].connect() as connection:
        migrate(connection)
