"""Database engine + session factory.

SQLite for local dev/tests, Postgres (Neon/Supabase) in production.
Always use `db.SessionLocal()` via the module (not `from app.db import SessionLocal`)
so tests can call `configure()` and swap the database.
"""
from datetime import datetime, timezone, timedelta, date

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.config import settings

IST = timezone(timedelta(hours=5, minutes=30))


class Base(DeclarativeBase):
    pass


def utcnow() -> datetime:
    """Naive UTC datetime (SQLite drops tz info, so we store naive UTC everywhere)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def now_ist() -> datetime:
    return datetime.now(IST)


def today_ist() -> date:
    return now_ist().date()


def normalize_url(url: str) -> str:
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    return url


engine = None
SessionLocal = None


def configure(url: str | None = None):
    global engine, SessionLocal
    url = normalize_url(url or settings.database_url)
    # hide_parameters: database errors must not print names and phone numbers into the logs
    kwargs = {"pool_pre_ping": True, "hide_parameters": True}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False, "timeout": 30}
    else:
        kwargs["pool_recycle"] = 240                          # Neon closes idle connections after 5 minutes
        kwargs["connect_args"] = {"prepare_threshold": None}  # prepared statements break behind a connection pooler
    engine = create_engine(url, **kwargs)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    return engine


def insert_ignore(s, model, **values):
    """INSERT ... ON CONFLICT DO NOTHING. Two requests may create the same brand or shipment at the same moment."""
    insert = postgresql.insert if s.get_bind().dialect.name == "postgresql" else sqlite.insert
    s.execute(insert(model).values(**values).on_conflict_do_nothing())


def init_db():
    """Create the tables. If a table is older than the code, add the columns it doesn't have yet."""
    from app import models  # noqa: F401  (registers tables)
    Base.metadata.create_all(engine)
    for table in Base.metadata.sorted_tables:
        existing = {column["name"] for column in inspect(engine).get_columns(table.name)}
        for column in table.columns:
            if column.name not in existing:
                with engine.begin() as connection:
                    connection.execute(text(f"ALTER TABLE {table.name} ADD COLUMN {column.name} {column.type.compile(engine.dialect)}"))


configure()
