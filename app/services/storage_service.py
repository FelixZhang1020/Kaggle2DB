from __future__ import annotations

import os
from pathlib import Path

from dotenv import dotenv_values, set_key

from app.core.config import get_settings

BASE_DIR = Path(__file__).resolve().parents[2]
ENV_PATH = BASE_DIR / ".env"


def get_storage_status(*, include_sensitive: bool = False) -> dict:
    settings = get_settings()
    backend = settings.normalized_backend
    postgres_password = settings.postgres_password if include_sensitive else ""
    return {
        "configured": settings.storage_configured,
        "initialized": settings.storage_initialized,
        "backend": backend,
        "postgres_host": settings.postgres_host,
        "postgres_port": settings.postgres_port,
        "postgres_db": settings.postgres_db,
        "postgres_user": settings.postgres_user,
        "postgres_password": postgres_password,
        "postgres_password_set": bool(settings.postgres_password),
        "duckdb_path": settings.duckdb_path,
    }


def _set_env(key: str, value: str) -> None:
    set_key(ENV_PATH, key, value, quote_mode="never")
    os.environ[key] = value


def _current_env_value(key: str, default: str = "") -> str:
    values = dotenv_values(ENV_PATH) if ENV_PATH.exists() else {}
    return str(values.get(key) or default)


def update_storage_config(
    *,
    backend: str,
    postgres_host: str | None,
    postgres_port: int | None,
    postgres_db: str | None,
    postgres_user: str | None,
    postgres_password: str | None,
    duckdb_path: str | None,
) -> dict:
    ENV_PATH.touch(exist_ok=True)

    backend = backend.strip().lower()
    if backend not in {"postgres", "duckdb"}:
        raise ValueError("Unsupported backend")

    if backend == "postgres":
        host = (postgres_host or _current_env_value("POSTGRES_HOST", "localhost")).strip()
        port = postgres_port or int(_current_env_value("POSTGRES_PORT", "55432"))
        db_name = (postgres_db or _current_env_value("POSTGRES_DB", "kaggle2db")).strip()
        user = (postgres_user or _current_env_value("POSTGRES_USER", "kaggle2db")).strip()
        password = (postgres_password or _current_env_value("POSTGRES_PASSWORD", "kaggle2db")).strip()

        if not all([host, db_name, user, password]):
            raise ValueError("Postgres configuration is incomplete")

        _set_env("POSTGRES_HOST", host)
        _set_env("POSTGRES_PORT", str(port))
        _set_env("POSTGRES_DB", db_name)
        _set_env("POSTGRES_USER", user)
        _set_env("POSTGRES_PASSWORD", password)

    if backend == "duckdb":
        db_file = (duckdb_path or _current_env_value("DUCKDB_PATH", "./data/local/kaggle2db.duckdb")).strip()
        if not db_file:
            raise ValueError("DuckDB path is required")
        _set_env("DUCKDB_PATH", db_file)

    _set_env("DB_BACKEND", backend)
    _set_env("STORAGE_INITIALIZED", "true")

    get_settings.cache_clear()
    return get_storage_status()
