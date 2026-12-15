"""SQLAlchemy database engine, session management, and initialization."""

from collections.abc import Generator
import os
from pathlib import Path
from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import NullPool

from app.config import settings


class Base(DeclarativeBase):
    """Declarative base for all ORM entities."""


def _normalize_url(database_url: str) -> str:
    """Accept Neon/Heroku-style URLs and route them through psycopg 3."""
    if database_url.startswith("postgres://"):
        return "postgresql+psycopg://" + database_url[len("postgres://") :]
    if database_url.startswith("postgresql://"):
        return "postgresql+psycopg://" + database_url[len("postgresql://") :]
    return database_url


def _make_engine(database_url: str) -> Engine:
    """Create a SQLAlchemy engine, ensuring SQLite parent directories and FK enforcement."""
    database_url = _normalize_url(database_url)
    connect_args: dict[str, object] = {}
    if database_url.startswith("sqlite:///"):
        db_file = database_url.removeprefix("sqlite:///")
        if db_file and db_file != ":memory:":
            Path(db_file).parent.mkdir(parents=True, exist_ok=True)
        connect_args["check_same_thread"] = False

    engine_kwargs: dict[str, object] = {}
    if os.environ.get("VERCEL") or os.environ.get("SERVERLESS") == "1":
        # Serverless instances are short-lived; holding pooled connections would
        # exhaust Neon's connection limits. NullPool opens/closes per checkout.
        engine_kwargs["poolclass"] = NullPool
    eng = create_engine(
        database_url, connect_args=connect_args, future=True, **engine_kwargs
    )

    if database_url.startswith("sqlite"):
        @event.listens_for(eng, "connect")
        def _set_sqlite_pragma(dbapi_connection, _connection_record) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    return eng


engine = _make_engine(settings.database_url)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def _apply_additive_migrations(target_engine: Engine) -> None:
    """Add nullable/defaulted columns introduced after the initial schema.

    SQLite and Postgres both support additive ALTER TABLE statements. This keeps
    existing local databases usable without requiring a full Alembic setup yet.
    """
    inspector = inspect(target_engine)
    dialect = target_engine.dialect.name
    bool_default = "0" if dialect == "sqlite" else "FALSE"
    bool_true = "1" if dialect == "sqlite" else "TRUE"

    columns: dict[str, list[tuple[str, str]]] = {
        "users": [
            ("email_verified", f"BOOLEAN NOT NULL DEFAULT {bool_true}"),
            ("verification_token_hash", "VARCHAR(64)"),
            ("verification_expires_at", "TIMESTAMP"),
            ("reset_token_hash", "VARCHAR(64)"),
            ("reset_expires_at", "TIMESTAMP"),
        ],
        "lease_rulebooks": [
            ("is_verified", f"BOOLEAN NOT NULL DEFAULT {bool_default}"),
            ("verification_override", f"BOOLEAN NOT NULL DEFAULT {bool_default}"),
            ("extraction_mode", "VARCHAR(32) NOT NULL DEFAULT 'unknown'"),
            ("llm_model", "VARCHAR(200)"),
            ("prompt_version", "VARCHAR(80)"),
            ("citation_checks_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("extraction_warnings_json", "TEXT NOT NULL DEFAULT '[]'"),
        ],
        "portfolios": [
            ("organization_id", "INTEGER"),
        ],
        "documents": [
            ("file_hash", "VARCHAR(64)"),
        ],
        "cam_statements": [
            ("printed_tenant_total", "NUMERIC(14, 2)"),
            ("controllable_total", "NUMERIC(14, 2)"),
            ("cap_limit_amount", "NUMERIC(14, 2)"),
            ("weighted_pro_rata_pct", "NUMERIC(8, 5)"),
            ("ingestion_warnings_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("audit_warnings_json", "TEXT NOT NULL DEFAULT '[]'"),
        ],
    }

    for table, table_columns in columns.items():
        if not inspector.has_table(table):
            continue
        existing = {column["name"] for column in inspector.get_columns(table)}
        with target_engine.begin() as conn:
            for name, ddl in table_columns:
                if name not in existing:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}"))


def init_db(target_engine: Engine | None = None) -> None:
    """Create all tables registered on Base metadata and apply additive migrations."""
    import app.models.entities  # noqa: F401

    eng = target_engine or engine
    Base.metadata.create_all(bind=eng)
    _apply_additive_migrations(eng)


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a scoped database session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
