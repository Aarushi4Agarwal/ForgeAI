"""SQLAlchemy engine, session factory and declarative base.

SQLite stores run *metadata* (status, scores, timestamps). Large detailed
artifacts (agent definitions, eval results, reports) live as JSON files under
``artifacts/runs/{run_id}`` so they are human-inspectable and committable.
"""

from collections.abc import Iterator

from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import get_settings


class Base(DeclarativeBase):
    """Base class for all ORM models (see app/models)."""


def build_engine(database_url: str) -> Engine:
    is_sqlite = database_url.startswith("sqlite")
    # FastAPI may serve a request on a different thread than the one that
    # created the connection, so SQLite's same-thread check must be disabled.
    connect_args = {"check_same_thread": False} if is_sqlite else {}
    engine = create_engine(database_url, connect_args=connect_args)

    if is_sqlite:

        @event.listens_for(engine, "connect")
        def _sqlite_pragmas(dbapi_connection, _record) -> None:  # type: ignore[no-untyped-def]
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            # WAL lets the background factory pipeline write while API reads.
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.close()

    return engine


engine = build_engine(get_settings().database_url)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    """FastAPI dependency yielding a request-scoped session."""
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


def init_database() -> None:
    """Create tables for all models (idempotent).

    Schema is created with ``create_all`` rather than migrations: the project
    has no deployed databases to migrate yet. Alembic would be the next step.
    """
    import app.models  # noqa: F401  (registers models on Base.metadata)

    Base.metadata.create_all(bind=engine)


def check_database(target: Engine | None = None) -> None:
    """Raise if the database cannot execute a trivial query."""
    with (target or engine).connect() as connection:
        connection.execute(text("SELECT 1"))
