import os
from contextlib import contextmanager
from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, scoped_session, sessionmaker


class Base(DeclarativeBase):
    pass


def _configure_sqlite_pragma(dbapi_connection, connection_record):
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON;")
    cursor.execute("PRAGMA journal_mode=WAL;")
    cursor.close()


def create_db_engine(database_url: str | None = None):
    url = database_url or os.getenv("DATABASE_URL", "sqlite:///placepilot.db")
    connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
    engine = create_engine(url, connect_args=connect_args, future=True)
    if url.startswith("sqlite"):
        event.listen(engine, "connect", _configure_sqlite_pragma)
    return engine


def create_session_factory(engine):
    return scoped_session(
        sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)
    )


def _ensure_agent_job_columns(engine) -> None:
    if not str(engine.url).startswith("sqlite"):
        return
    new_cols = {
        "worker_id": "VARCHAR(128)",
        "claimed_at": "DATETIME",
        "last_heartbeat": "DATETIME",
        "lease_expires_at": "DATETIME",
        "next_retry_at": "DATETIME",
        "last_completed_step": "INTEGER NOT NULL DEFAULT 0",
    }
    with engine.begin() as conn:
        rows = conn.exec_driver_sql("PRAGMA table_info(agent_jobs);").fetchall()
        existing = {r[1] for r in rows}
        for col_name, col_type in new_cols.items():
            if col_name not in existing:
                conn.exec_driver_sql(
                    f"ALTER TABLE agent_jobs ADD COLUMN {col_name} {col_type};"
                )


def init_db(engine) -> None:
    import app.models  # noqa: F401
    Base.metadata.create_all(bind=engine)
    _ensure_agent_job_columns(engine)


@contextmanager
def session_scope(session_factory):
    session = session_factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
