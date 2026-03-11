from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.db.models import Base

_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None
_engine_key: tuple[str, str] | None = None


class StorageNotConfiguredError(RuntimeError):
    pass


def storage_is_configured(settings: Settings | None = None) -> bool:
    cfg = settings or get_settings()
    return cfg.storage_configured


def _make_engine_key(settings: Settings) -> tuple[str, str]:
    backend = settings.normalized_backend
    if backend == "postgres":
        return (backend, settings.postgres_url)
    if backend == "duckdb":
        db_file = Path(settings.duckdb_path).expanduser().resolve()
        return (backend, str(db_file))
    return ("", "")


def _build_engine(settings: Settings) -> Engine:
    backend = settings.normalized_backend
    if not settings.storage_configured:
        raise StorageNotConfiguredError("Storage backend is not configured. Open /setup-storage first.")

    if backend == "duckdb":
        db_file = Path(settings.duckdb_path).expanduser().resolve()
        db_file.parent.mkdir(parents=True, exist_ok=True)
        return create_engine(f"duckdb:///{db_file}", future=True)

    if backend == "postgres":
        return create_engine(settings.postgres_url, pool_pre_ping=True, future=True)

    raise StorageNotConfiguredError("Unsupported storage backend. Open /setup-storage to reconfigure.")


def reconfigure_session() -> None:
    global _engine, _session_factory, _engine_key
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _session_factory = None
    _engine_key = None


def _ensure_session_factory() -> sessionmaker[Session]:
    global _engine, _session_factory, _engine_key

    settings = get_settings()
    current_key = _make_engine_key(settings)

    if _session_factory is not None and _engine_key == current_key:
        return _session_factory

    if _engine is not None:
        _engine.dispose()

    _engine = _build_engine(settings)
    _session_factory = sessionmaker(bind=_engine, autoflush=False, autocommit=False, future=True)
    _engine_key = current_key
    return _session_factory


def get_engine() -> Engine:
    _ensure_session_factory()
    if _engine is None:
        raise StorageNotConfiguredError("Storage backend is not configured. Open /setup-storage first.")
    return _engine


def create_session() -> Session:
    factory = _ensure_session_factory()
    return factory()


def _safe_exec(conn, sql_text: str) -> None:
    try:
        conn.execute(text(sql_text))
    except Exception:
        # Some dialects differ in ALTER syntax support; this bootstrap is best-effort.
        pass


def _init_duckdb_tables(engine: Engine) -> None:
    with engine.begin() as conn:
        conn.execute(text("CREATE SEQUENCE IF NOT EXISTS meta.datasets_id_seq START 1"))
        conn.execute(text("CREATE SEQUENCE IF NOT EXISTS meta.dataset_files_id_seq START 1"))
        conn.execute(text("CREATE SEQUENCE IF NOT EXISTS meta.columns_id_seq START 1"))
        conn.execute(text("CREATE SEQUENCE IF NOT EXISTS meta.ingestion_runs_id_seq START 1"))

        conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS meta.datasets (
                  id BIGINT PRIMARY KEY DEFAULT nextval('meta.datasets_id_seq'),
                  source VARCHAR NOT NULL DEFAULT 'kaggle',
                  slug VARCHAR NOT NULL,
                  sample_schema VARCHAR,
                  title VARCHAR,
                  owner_slug VARCHAR,
                  url VARCHAR,
                  description TEXT,
                  license_name VARCHAR,
                  kaggle_last_updated TIMESTAMP,
                  last_synced_at TIMESTAMP NOT NULL DEFAULT current_timestamp,
                  created_at TIMESTAMP NOT NULL DEFAULT current_timestamp
                )
                """
            )
        )
        conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS meta.dataset_files (
                  id BIGINT PRIMARY KEY DEFAULT nextval('meta.dataset_files_id_seq'),
                  dataset_id BIGINT NOT NULL,
                  file_name VARCHAR NOT NULL,
                  file_format VARCHAR,
                  file_size_bytes BIGINT,
                  table_schema VARCHAR,
                  table_name VARCHAR,
                  total_rows BIGINT,
                  sampled_rows BIGINT,
                  sha256 VARCHAR,
                  created_at TIMESTAMP NOT NULL DEFAULT current_timestamp
                )
                """
            )
        )
        conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS meta.columns (
                  id BIGINT PRIMARY KEY DEFAULT nextval('meta.columns_id_seq'),
                  dataset_file_id BIGINT NOT NULL,
                  column_name VARCHAR NOT NULL,
                  inferred_dtype VARCHAR,
                  suggested_sql_type VARCHAR,
                  null_ratio DOUBLE,
                  distinct_ratio DOUBLE,
                  min_value TEXT,
                  max_value TEXT,
                  sample_values JSON,
                  created_at TIMESTAMP NOT NULL DEFAULT current_timestamp
                )
                """
            )
        )
        conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS meta.ingestion_runs (
                  id BIGINT PRIMARY KEY DEFAULT nextval('meta.ingestion_runs_id_seq'),
                  dataset_id BIGINT,
                  source VARCHAR NOT NULL DEFAULT 'kaggle',
                  dataset_ref VARCHAR NOT NULL,
                  target_schema VARCHAR NOT NULL DEFAULT 'sample',
                  ingestion_mode VARCHAR NOT NULL DEFAULT 'sample',
                  status VARCHAR NOT NULL DEFAULT 'queued',
                  sample_rows_requested BIGINT NOT NULL DEFAULT 1000,
                  sample_seed BIGINT NOT NULL DEFAULT 42,
                  started_at TIMESTAMP,
                  completed_at TIMESTAMP,
                  error_message TEXT,
                  details JSON,
                  created_at TIMESTAMP NOT NULL DEFAULT current_timestamp
                )
                """
            )
        )
        conn.execute(text("CREATE SCHEMA IF NOT EXISTS src_kaggle"))


def init_db() -> None:
    settings = get_settings()
    if not settings.storage_configured:
        return

    engine = get_engine()

    with engine.begin() as conn:
        conn.execute(text("CREATE SCHEMA IF NOT EXISTS meta"))
        conn.execute(text("CREATE SCHEMA IF NOT EXISTS sample"))

    if settings.normalized_backend == "duckdb":
        _init_duckdb_tables(engine)
        return

    Base.metadata.create_all(bind=engine)

    with engine.begin() as conn:
        _safe_exec(conn, "ALTER TABLE meta.datasets ADD COLUMN IF NOT EXISTS source VARCHAR(50) NOT NULL DEFAULT 'kaggle'")
        _safe_exec(conn, "ALTER TABLE meta.datasets ADD COLUMN IF NOT EXISTS sample_schema VARCHAR(63)")
        _safe_exec(conn, "ALTER TABLE meta.dataset_files ADD COLUMN IF NOT EXISTS table_schema VARCHAR(63)")
        _safe_exec(
            conn,
            "ALTER TABLE meta.ingestion_runs ADD COLUMN IF NOT EXISTS source VARCHAR(50) NOT NULL DEFAULT 'kaggle'",
        )
        _safe_exec(
            conn,
            "ALTER TABLE meta.ingestion_runs ADD COLUMN IF NOT EXISTS target_schema VARCHAR(63) NOT NULL DEFAULT 'sample'",
        )
        _safe_exec(
            conn,
            "ALTER TABLE meta.ingestion_runs ADD COLUMN IF NOT EXISTS ingestion_mode VARCHAR(20) NOT NULL DEFAULT 'sample'",
        )

        _safe_exec(conn, "UPDATE meta.datasets SET source = 'kaggle' WHERE source IS NULL")
        _safe_exec(conn, "UPDATE meta.datasets SET sample_schema = 'sample' WHERE sample_schema IS NULL")
        _safe_exec(conn, "UPDATE meta.dataset_files SET table_schema = 'sample' WHERE table_schema IS NULL")
        _safe_exec(conn, "UPDATE meta.ingestion_runs SET source = 'kaggle' WHERE source IS NULL")
        _safe_exec(conn, "UPDATE meta.ingestion_runs SET target_schema = 'sample' WHERE target_schema IS NULL")
        _safe_exec(conn, "UPDATE meta.ingestion_runs SET ingestion_mode = 'sample' WHERE ingestion_mode IS NULL")

        conn.execute(text("CREATE SCHEMA IF NOT EXISTS src_kaggle"))


def get_db() -> Generator[Session, None, None]:
    try:
        factory = _ensure_session_factory()
    except StorageNotConfiguredError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    db = factory()
    try:
        yield db
    finally:
        db.close()
