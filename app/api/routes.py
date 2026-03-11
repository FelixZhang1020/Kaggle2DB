from __future__ import annotations

import re
from datetime import datetime, timezone

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from sqlalchemy import desc, func, select, text
from sqlalchemy.orm import Session

from app.api.schemas import (
    DatasetOut,
    IngestionCreate,
    IngestionRunOut,
    KaggleSettingsOut,
    KaggleSettingsUpdate,
    StorageConfigUpdate,
    StorageStatusOut,
)
from app.core.config import get_settings
from app.db.models import ColumnProfile, Dataset, DatasetFile, IngestionRun
from app.db.session import create_session, get_db, init_db, reconfigure_session
from app.services.ingestion_service import IngestionService
from app.services.settings_service import get_kaggle_settings, update_kaggle_settings
from app.services.storage_service import get_storage_status, update_storage_config
from app.services.utils import detect_source, parse_dataset_slug

router = APIRouter(prefix="/api", tags=["api"])
IDENTIFIER_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")


def _validate_identifier(value: str, label: str) -> str:
    if not IDENTIFIER_RE.fullmatch(value):
        raise HTTPException(status_code=400, detail=f"Invalid {label}")
    return value


def _execute_ingestion(run_id: int) -> None:
    db = create_session()
    try:
        service = IngestionService(db)
        service.run(run_id)
    finally:
        db.close()


@router.get("/health")
def healthcheck() -> dict[str, str]:
    return {"status": "ok"}


@router.post("/ingestions", response_model=IngestionRunOut)
def create_ingestion(
    payload: IngestionCreate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
) -> IngestionRun:
    source = detect_source(payload.dataset_ref)
    target_schema = _validate_identifier(payload.target_schema.strip().lower(), "target_schema")
    ingestion_mode = payload.ingestion_mode
    sample_rows_requested = payload.sample_rows if ingestion_mode == "sample" else 0
    existing_dataset: Dataset | None = None

    if source == "kaggle":
        try:
            slug = parse_dataset_slug(payload.dataset_ref)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        existing_dataset = db.execute(select(Dataset).where(Dataset.slug == slug)).scalar_one_or_none()
        if existing_dataset and not payload.force_update:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "dataset_exists",
                    "message": "Dataset already exists. Confirm update to re-ingest latest data.",
                    "dataset": {
                        "id": existing_dataset.id,
                        "slug": existing_dataset.slug,
                        "title": existing_dataset.title,
                        "source": existing_dataset.source,
                        "sample_schema": existing_dataset.sample_schema,
                        "requested_schema": target_schema,
                        "requested_ingestion_mode": ingestion_mode,
                        "requested_sample_rows": sample_rows_requested,
                        "last_synced_at": existing_dataset.last_synced_at.isoformat()
                        if existing_dataset.last_synced_at
                        else None,
                    },
                },
            )

    run = IngestionRun(
        dataset_id=existing_dataset.id if existing_dataset else None,
        source=source,
        dataset_ref=payload.dataset_ref,
        target_schema=target_schema,
        ingestion_mode=ingestion_mode,
        status="queued",
        sample_rows_requested=sample_rows_requested,
        sample_seed=payload.sample_seed,
        details={
            "progress": {
                "phase": "queued",
                "message": "Queued for ingestion",
                "percent": 0,
                "processed_files": 0,
                "total_files": 0,
            }
        },
    )
    db.add(run)
    db.commit()
    db.refresh(run)

    background_tasks.add_task(_execute_ingestion, run.id)
    return run


@router.get("/runs", response_model=list[IngestionRunOut])
def list_runs(db: Session = Depends(get_db), limit: int = Query(default=50, ge=1, le=500)) -> list[IngestionRun]:
    rows = db.execute(select(IngestionRun).order_by(desc(IngestionRun.id)).limit(limit)).scalars().all()
    return rows


@router.get("/process/summary")
def process_summary(db: Session = Depends(get_db)) -> dict:
    storage = get_storage_status()
    kaggle = get_kaggle_settings()
    dataset_count = int(db.execute(select(func.count()).select_from(Dataset)).scalar_one() or 0)

    latest_run = db.execute(select(IngestionRun).order_by(desc(IngestionRun.id)).limit(1)).scalar_one_or_none()
    latest_success = (
        db.execute(select(IngestionRun).where(IngestionRun.status == "completed").order_by(desc(IngestionRun.id)).limit(1))
        .scalars()
        .first()
    )

    def run_payload(run: IngestionRun | None) -> dict | None:
        if not run:
            return None
        progress = run.details.get("progress") if isinstance(run.details, dict) else {}
        return {
            "id": run.id,
            "status": run.status,
            "dataset_ref": run.dataset_ref,
            "target_schema": run.target_schema,
            "ingestion_mode": run.ingestion_mode,
            "created_at": run.created_at.isoformat() if run.created_at else None,
            "started_at": run.started_at.isoformat() if run.started_at else None,
            "completed_at": run.completed_at.isoformat() if run.completed_at else None,
            "progress": progress if isinstance(progress, dict) else {},
        }

    recent_success = False
    if latest_success:
        completed_marker = latest_success.completed_at or latest_success.created_at
        if completed_marker:
            recent_success = (datetime.now(timezone.utc) - completed_marker).total_seconds() <= 7 * 24 * 3600

    kaggle_ready = bool(kaggle.get("username")) and bool(kaggle.get("has_key"))
    return {
        "storage": {
            "configured": bool(storage.get("configured")),
            "initialized": bool(storage.get("initialized")),
            "backend": storage.get("backend", "unknown"),
        },
        "kaggle": {
            "username": kaggle.get("username", ""),
            "has_key": bool(kaggle.get("has_key")),
            "ready": kaggle_ready,
        },
        "datasets": {"count": dataset_count},
        "runs": {
            "latest": run_payload(latest_run),
            "latest_success": run_payload(latest_success),
            "recent_success": recent_success,
        },
    }


@router.get("/datasets", response_model=list[DatasetOut])
def list_datasets(db: Session = Depends(get_db), limit: int = Query(default=100, ge=1, le=500)) -> list[Dataset]:
    rows = db.execute(select(Dataset).order_by(desc(Dataset.id)).limit(limit)).scalars().all()
    return rows


@router.get("/datasets/{dataset_id}")
def dataset_detail(dataset_id: int, db: Session = Depends(get_db)) -> dict:
    dataset = db.get(Dataset, dataset_id)
    if not dataset:
        raise HTTPException(status_code=404, detail="Dataset not found")

    latest_run = db.execute(
        select(IngestionRun)
        .where(IngestionRun.dataset_id == dataset_id)
        .order_by(desc(IngestionRun.id))
        .limit(1)
    ).scalar_one_or_none()

    files = db.execute(
        select(DatasetFile).where(DatasetFile.dataset_id == dataset_id).order_by(DatasetFile.file_name.asc())
    ).scalars().all()

    file_payload: list[dict] = []
    for file_row in files:
        columns = db.execute(
            select(ColumnProfile)
            .where(ColumnProfile.dataset_file_id == file_row.id)
            .order_by(ColumnProfile.column_name.asc())
        ).scalars().all()

        file_payload.append(
            {
                "id": file_row.id,
                "file_name": file_row.file_name,
                "file_format": file_row.file_format,
                "file_size_bytes": file_row.file_size_bytes,
                "table_schema": file_row.table_schema,
                "table_name": file_row.table_name,
                "total_rows": file_row.total_rows,
                "sampled_rows": file_row.sampled_rows,
                "sha256": file_row.sha256,
                "columns": [
                    {
                        "column_name": col.column_name,
                        "inferred_dtype": col.inferred_dtype,
                        "suggested_sql_type": col.suggested_sql_type,
                        "null_ratio": col.null_ratio,
                        "distinct_ratio": col.distinct_ratio,
                        "min_value": col.min_value,
                        "max_value": col.max_value,
                        "sample_values": col.sample_values,
                    }
                    for col in columns
                ],
            }
        )

    return {
        "dataset": {
            "id": dataset.id,
            "source": dataset.source,
            "sample_schema": dataset.sample_schema,
            "slug": dataset.slug,
            "title": dataset.title,
            "owner_slug": dataset.owner_slug,
            "url": dataset.url,
            "license_name": dataset.license_name,
            "kaggle_last_updated": dataset.kaggle_last_updated,
            "last_synced_at": dataset.last_synced_at,
            "latest_run": {
                "id": latest_run.id,
                "ingestion_mode": latest_run.ingestion_mode,
                "sample_rows_requested": latest_run.sample_rows_requested,
                "status": latest_run.status,
                "created_at": latest_run.created_at,
            }
            if latest_run
            else None,
        },
        "files": file_payload,
    }


@router.get("/datasets/{dataset_id}/preview")
def dataset_preview(
    dataset_id: int,
    file_id: int,
    limit: int = Query(default=10, ge=1, le=200),
    db: Session = Depends(get_db),
) -> dict:
    dataset = db.get(Dataset, dataset_id)
    if not dataset:
        raise HTTPException(status_code=404, detail="Dataset not found")

    file_row = db.execute(
        select(DatasetFile).where(DatasetFile.id == file_id, DatasetFile.dataset_id == dataset_id)
    ).scalar_one_or_none()
    if not file_row or not file_row.table_name:
        raise HTTPException(status_code=404, detail="Dataset file not found")

    table_schema = file_row.table_schema or dataset.sample_schema or "sample"
    table_schema = _validate_identifier(table_schema, "schema")
    preview_sql = text(f'SELECT * FROM "{table_schema}"."{file_row.table_name}" LIMIT :limit')
    result = db.execute(preview_sql, {"limit": limit})
    rows = [dict(row._mapping) for row in result]

    return {
        "dataset_id": dataset_id,
        "file_id": file_id,
        "schema_name": table_schema,
        "table_name": file_row.table_name,
        "row_count": len(rows),
        "rows": rows,
    }


@router.get("/db/catalog")
def db_catalog(db: Session = Depends(get_db)) -> dict:
    settings = get_settings()
    if settings.normalized_backend == "duckdb":
        rows = db.execute(
            text(
                """
                SELECT
                  table_schema AS schema_name,
                  table_name,
                  CAST(NULL AS BIGINT) AS row_estimate
                FROM information_schema.tables
                WHERE table_type = 'BASE TABLE'
                  AND (
                    table_schema = 'meta'
                    OR table_schema = 'sample'
                    OR table_schema LIKE 'src_%'
                  )
                ORDER BY table_schema, table_name
                """
            )
        ).fetchall()
    else:
        rows = db.execute(
            text(
                """
                SELECT
                  n.nspname AS schema_name,
                  c.relname AS table_name,
                  COALESCE(s.n_live_tup, 0)::bigint AS row_estimate
                FROM pg_class c
                JOIN pg_namespace n ON n.oid = c.relnamespace
                LEFT JOIN pg_stat_user_tables s
                  ON s.schemaname = n.nspname AND s.relname = c.relname
                WHERE c.relkind = 'r'
                  AND (
                    n.nspname = 'meta'
                    OR n.nspname = 'sample'
                    OR n.nspname LIKE 'src_%'
                  )
                ORDER BY n.nspname, c.relname
                """
            )
        ).fetchall()

    grouped: dict[str, list[dict]] = {}
    for row in rows:
        schema_name = row.schema_name
        grouped.setdefault(schema_name, []).append(
            {"table_name": row.table_name, "row_estimate": int(row.row_estimate or 0)}
        )

    return {
        "schemas": [{"schema_name": schema, "tables": tables} for schema, tables in grouped.items()]
    }


@router.get("/db/preview")
def db_preview(
    schema: str = Query(...),
    table: str = Query(...),
    limit: int = Query(default=20, ge=1, le=500),
    db: Session = Depends(get_db),
) -> dict:
    schema_name = _validate_identifier(schema, "schema")
    table_name = _validate_identifier(table, "table")

    exists = db.execute(
        text(
            """
            SELECT 1
            FROM information_schema.tables
            WHERE table_schema = :schema_name
              AND table_name = :table_name
            LIMIT 1
            """
        ),
        {"schema_name": schema_name, "table_name": table_name},
    ).scalar_one_or_none()
    if not exists:
        raise HTTPException(status_code=404, detail="Table not found")

    preview_sql = text(f'SELECT * FROM "{schema_name}"."{table_name}" LIMIT :limit')
    result = db.execute(preview_sql, {"limit": limit})
    rows = [dict(row._mapping) for row in result]
    return {
        "schema_name": schema_name,
        "table_name": table_name,
        "row_count": len(rows),
        "rows": rows,
    }


@router.get("/settings/kaggle", response_model=KaggleSettingsOut)
def read_kaggle_settings() -> dict:
    return get_kaggle_settings()


@router.put("/settings/kaggle", response_model=KaggleSettingsOut)
def write_kaggle_settings(payload: KaggleSettingsUpdate) -> dict:
    updated = update_kaggle_settings(payload.username, payload.key)
    get_settings.cache_clear()
    return updated


@router.get("/storage/status", response_model=StorageStatusOut)
def read_storage_status() -> dict:
    return get_storage_status()


@router.put("/storage/config", response_model=StorageStatusOut)
def write_storage_config(payload: StorageConfigUpdate) -> dict:
    try:
        updated = update_storage_config(
            backend=payload.backend,
            postgres_host=payload.postgres_host,
            postgres_port=payload.postgres_port,
            postgres_db=payload.postgres_db,
            postgres_user=payload.postgres_user,
            postgres_password=payload.postgres_password,
            duckdb_path=payload.duckdb_path,
        )
        get_settings.cache_clear()
        reconfigure_session()
        init_db()
        return updated
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=f"Failed to initialize storage: {exc}") from exc
