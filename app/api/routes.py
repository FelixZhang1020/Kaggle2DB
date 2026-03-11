from __future__ import annotations

import re
import threading
from collections import defaultdict
from datetime import datetime, timezone

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from sqlalchemy import delete, desc, false, func, select, text
from sqlalchemy.orm import Session

from app.api.schemas import (
    IngestionCreate,
    IngestionRunOut,
    KaggleDatasetFilesOut,
    KaggleSettingsOut,
    KaggleSettingsUpdate,
    StorageConfigUpdate,
    StorageStatusOut,
)
from app.core.config import get_settings
from app.db.models import ColumnProfile, Dataset, DatasetFile, IngestionRun
from app.db.session import create_session, get_db, init_db, reconfigure_session
from app.services.ingestion_service import IngestionService
from app.services.kaggle_client import KaggleClient
from app.services.settings_service import get_kaggle_settings, update_kaggle_settings
from app.services.storage_service import get_storage_status, update_storage_config
from app.services.utils import detect_source, parse_dataset_slug

router = APIRouter(prefix="/api", tags=["api"])
IDENTIFIER_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")


def _validate_identifier(value: str, label: str) -> str:
    if not IDENTIFIER_RE.fullmatch(value):
        raise HTTPException(status_code=400, detail=f"Invalid {label}")
    return value


def _quote_ident(value: str) -> str:
    return '"' + str(value).replace('"', '""') + '"'


_cancelled_runs: set[int] = set()
_cancelled_runs_lock = threading.Lock()


def _is_run_cancelled(run_id: int) -> bool:
    with _cancelled_runs_lock:
        return run_id in _cancelled_runs


def _execute_ingestion(run_id: int) -> None:
    db = create_session()
    try:
        service = IngestionService(db, cancel_check=lambda: _is_run_cancelled(run_id))
        service.run(run_id)
    finally:
        with _cancelled_runs_lock:
            _cancelled_runs.discard(run_id)
        db.close()


@router.get("/health")
def healthcheck() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/kaggle/files", response_model=KaggleDatasetFilesOut)
def list_kaggle_files(dataset_ref: str = Query(..., min_length=3)) -> dict:
    source = detect_source(dataset_ref)
    if source != "kaggle":
        raise HTTPException(status_code=400, detail="Only Kaggle dataset references are supported")

    try:
        slug = parse_dataset_slug(dataset_ref)
        files = KaggleClient().list_dataset_files(slug)
        return {"slug": slug, "files": files}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=f"Failed to fetch dataset files: {exc}") from exc


@router.post("/ingestions", response_model=IngestionRunOut)
def create_ingestion(
    payload: IngestionCreate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
) -> IngestionRun:
    source = detect_source(payload.dataset_ref)
    if source != "kaggle":
        raise HTTPException(status_code=400, detail="Only Kaggle dataset references are supported")
    target_schema = _validate_identifier(payload.target_schema.strip().lower(), "target_schema")
    ingestion_mode = payload.ingestion_mode
    sample_rows_requested = payload.sample_rows if ingestion_mode == "sample" else 0
    selected_files = payload.selected_files or []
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
                        "requested_selected_files": selected_files,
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
            "selected_files": selected_files,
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


@router.delete("/runs")
def clear_runs(db: Session = Depends(get_db)) -> dict:
    active_count = int(
        db.execute(
            select(func.count())
            .select_from(IngestionRun)
            .where(IngestionRun.status.in_(["queued", "running"]))
        ).scalar_one()
        or 0
    )
    if active_count > 0:
        raise HTTPException(status_code=409, detail="Cannot clear run logs while there are active runs")

    count = int(
        db.execute(delete(IngestionRun).where(IngestionRun.status.in_(["completed", "failed"]))).rowcount or 0
    )
    db.commit()
    return {"deleted": count}


@router.post("/runs/{run_id}/cancel")
def cancel_run(run_id: int, db: Session = Depends(get_db)) -> dict:
    run = db.get(IngestionRun, run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    if run.status not in ("queued", "running"):
        raise HTTPException(status_code=400, detail="Run is not active")
    with _cancelled_runs_lock:
        _cancelled_runs.add(run_id)
    return {"cancelled": True, "run_id": run_id}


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


@router.get("/datasets")
def list_datasets(db: Session = Depends(get_db), limit: int = Query(default=100, ge=1, le=500)) -> list[dict]:
    datasets = db.execute(select(Dataset).order_by(desc(Dataset.id)).limit(limit)).scalars().all()

    dataset_ids = [d.id for d in datasets]
    stats_map: dict[int, dict] = {}
    if dataset_ids:
        file_stats = db.execute(
            select(
                DatasetFile.dataset_id,
                func.count(DatasetFile.id).label("file_count"),
                func.coalesce(func.sum(DatasetFile.total_rows), 0).label("total_rows"),
                func.coalesce(func.sum(DatasetFile.sampled_rows), 0).label("sampled_rows"),
                func.coalesce(func.sum(DatasetFile.file_size_bytes), 0).label("total_size_bytes"),
            )
            .where(DatasetFile.dataset_id.in_(dataset_ids))
            .group_by(DatasetFile.dataset_id)
        ).all()
        for row in file_stats:
            stats_map[row.dataset_id] = {
                "file_count": int(row.file_count),
                "total_rows": int(row.total_rows),
                "sampled_rows": int(row.sampled_rows),
                "total_size_bytes": int(row.total_size_bytes),
            }

    empty_stats = {"file_count": 0, "total_rows": 0, "sampled_rows": 0, "total_size_bytes": 0}
    return [
        {
            "id": d.id,
            "source": d.source,
            "sample_schema": d.sample_schema,
            "slug": d.slug,
            "title": d.title,
            "owner_slug": d.owner_slug,
            "url": d.url,
            "license_name": d.license_name,
            "kaggle_last_updated": d.kaggle_last_updated,
            "last_synced_at": d.last_synced_at,
            **stats_map.get(d.id, empty_stats),
        }
        for d in datasets
    ]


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
    file_ids = [row.id for row in files]
    columns_by_file: dict[int, list[ColumnProfile]] = defaultdict(list)
    if file_ids:
        all_columns = db.execute(
            select(ColumnProfile)
            .where(ColumnProfile.dataset_file_id.in_(file_ids))
            .order_by(ColumnProfile.dataset_file_id.asc(), ColumnProfile.column_name.asc())
        ).scalars().all()
        for col in all_columns:
            columns_by_file[col.dataset_file_id].append(col)

    file_payload: list[dict] = []
    for file_row in files:
        columns = columns_by_file.get(file_row.id, [])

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
    table_name = _validate_identifier(file_row.table_name, "table")
    preview_sql = text(f"SELECT * FROM {_quote_ident(table_schema)}.{_quote_ident(table_name)} LIMIT :limit")
    result = db.execute(preview_sql, {"limit": limit})
    rows = [dict(row._mapping) for row in result]

    return {
        "dataset_id": dataset_id,
        "file_id": file_id,
        "schema_name": table_schema,
        "table_name": table_name,
        "row_count": len(rows),
        "rows": rows,
    }


@router.delete("/schemas/{schema_name}")
def delete_schema(schema_name: str, db: Session = Depends(get_db)) -> dict:
    schema_name = _validate_identifier(schema_name, "schema")
    protected_schemas = {"meta", "information_schema", "pg_catalog"}
    if schema_name in protected_schemas or schema_name.startswith("pg_"):
        raise HTTPException(status_code=400, detail=f"Schema '{schema_name}' is protected and cannot be deleted")

    try:
        schema_exists = bool(
            db.execute(
                text(
                    """
                    SELECT 1
                    FROM information_schema.schemata
                    WHERE schema_name = :schema_name
                    LIMIT 1
                    """
                ),
                {"schema_name": schema_name},
            ).scalar_one_or_none()
        )
        if not schema_exists:
            raise HTTPException(status_code=404, detail="Schema not found")

        table_rows = db.execute(
            text(
                """
                SELECT table_name
                FROM information_schema.tables
                WHERE table_schema = :schema_name
                  AND table_type = 'BASE TABLE'
                ORDER BY table_name
                """
            ),
            {"schema_name": schema_name},
        ).all()
        table_names = [str(row.table_name) for row in table_rows]
        for table_name in table_names:
            db.execute(text(f"DROP TABLE IF EXISTS {_quote_ident(schema_name)}.{_quote_ident(table_name)}"))

        dataset_ids = [
            int(row[0])
            for row in db.execute(select(Dataset.id).where(Dataset.sample_schema == schema_name)).all()
        ]

        files_dataset_condition = DatasetFile.dataset_id.in_(dataset_ids) if dataset_ids else false()
        file_id_rows = db.execute(
            select(DatasetFile.id).where((DatasetFile.table_schema == schema_name) | files_dataset_condition)
        ).all()
        file_ids = [int(row[0]) for row in file_id_rows]

        deleted_columns = 0
        if file_ids:
            deleted_columns = int(
                db.execute(delete(ColumnProfile).where(ColumnProfile.dataset_file_id.in_(file_ids))).rowcount or 0
            )

        deleted_files = int(
            db.execute(
                delete(DatasetFile).where(
                    (DatasetFile.table_schema == schema_name) | files_dataset_condition
                )
            ).rowcount
            or 0
        )

        runs_dataset_condition = IngestionRun.dataset_id.in_(dataset_ids) if dataset_ids else false()
        deleted_runs = int(
            db.execute(
                delete(IngestionRun).where(
                    (IngestionRun.target_schema == schema_name) | runs_dataset_condition
                )
            ).rowcount
            or 0
        )

        deleted_datasets = 0
        if dataset_ids:
            deleted_datasets = int(db.execute(delete(Dataset).where(Dataset.id.in_(dataset_ids))).rowcount or 0)

        db.execute(text(f"DROP SCHEMA IF EXISTS {_quote_ident(schema_name)} CASCADE"))
        db.commit()

        return {
            "deleted": True,
            "schema_name": schema_name,
            "dropped_tables": table_names,
            "deleted_datasets": deleted_datasets,
            "deleted_runs": deleted_runs,
            "deleted_files": deleted_files,
            "deleted_columns": deleted_columns,
        }
    except HTTPException:
        db.rollback()
        raise
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        raise HTTPException(status_code=400, detail=f"Failed to delete schema: {exc}") from exc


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
                  AND table_schema NOT IN ('information_schema', 'pg_catalog')
                  AND table_schema NOT LIKE 'pg_temp_%'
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
                  COALESCE(NULLIF(s.n_live_tup, 0), NULLIF(c.reltuples::bigint, 0), 0)::bigint AS row_estimate
                FROM pg_class c
                JOIN pg_namespace n ON n.oid = c.relnamespace
                LEFT JOIN pg_stat_user_tables s
                  ON s.schemaname = n.nspname AND s.relname = c.relname
                WHERE c.relkind = 'r'
                  AND n.nspname NOT IN ('pg_catalog', 'information_schema')
                  AND n.nspname NOT LIKE 'pg_toast%'
                  AND n.nspname NOT LIKE 'pg_temp_%'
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
    previous_status = get_storage_status(include_sensitive=True)

    def _rollback_storage() -> None:
        prev_backend = (previous_status.get("backend") or "").strip().lower()
        if prev_backend not in {"postgres", "duckdb"}:
            return
        update_storage_config(
            backend=prev_backend,
            postgres_host=previous_status.get("postgres_host"),
            postgres_port=previous_status.get("postgres_port"),
            postgres_db=previous_status.get("postgres_db"),
            postgres_user=previous_status.get("postgres_user"),
            postgres_password=previous_status.get("postgres_password"),
            duckdb_path=previous_status.get("duckdb_path"),
        )
        get_settings.cache_clear()
        reconfigure_session()
        init_db()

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
        _rollback_storage()
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        try:
            _rollback_storage()
        except Exception:
            pass
        raise HTTPException(
            status_code=400,
            detail=f"Failed to initialize storage (reverted to previous backend): {exc}",
        ) from exc
