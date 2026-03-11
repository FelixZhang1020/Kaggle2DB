from __future__ import annotations

import io
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd
from sqlalchemy import delete, select, text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import ColumnProfile, Dataset, DatasetFile, IngestionRun
from app.services.kaggle_client import KaggleClient
from app.services.utils import (
    detect_source,
    file_sha256,
    infer_sql_type,
    parse_dataset_slug,
    sanitize_sql_identifier,
)


class IngestionCancelled(Exception):
    pass


class IngestionService:
    def __init__(
        self,
        db: Session,
        kaggle_client: KaggleClient | None = None,
        cancel_check: Any | None = None,
    ) -> None:
        self.db = db
        self.settings = get_settings()
        self.kaggle_client = kaggle_client or KaggleClient()
        self._cancel_check = cancel_check

    def _check_cancelled(self) -> None:
        if self._cancel_check and self._cancel_check():
            raise IngestionCancelled("Ingestion cancelled by user")

    def run(self, run_id: int) -> None:
        run = self.db.get(IngestionRun, run_id)
        if not run:
            return

        run.status = "running"
        run.started_at = datetime.now(timezone.utc)
        run.error_message = None
        self.db.commit()
        self._update_progress(
            run,
            phase="prepare",
            message="Preparing ingestion job",
            percent=5,
            processed_files=0,
            total_files=0,
        )

        try:
            source = run.source or detect_source(run.dataset_ref)
            sample_schema = run.target_schema
            ingestion_mode = (run.ingestion_mode or "sample").lower()
            slug = parse_dataset_slug(run.dataset_ref)
            run_details = run.details.copy() if isinstance(run.details, dict) else {}
            selected_files_requested = (
                run_details.get("selected_files") if isinstance(run_details.get("selected_files"), list) else None
            )
            timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
            dataset_dir = (
                Path(self.settings.data_root)
                / "extracted"
                / sanitize_sql_identifier(slug.replace("/", "_"), max_len=80)
                / timestamp
            )

            self.db.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{sample_schema}"'))
            self.db.commit()
            self._update_progress(
                run,
                phase="download",
                message=(
                    f"Downloading selected files from {slug} ({len(selected_files_requested)} files requested)"
                    if selected_files_requested
                    else f"Downloading dataset {slug} from Kaggle API"
                ),
                percent=12,
                processed_files=0,
                total_files=0,
            )

            self._check_cancelled()

            def _on_download_progress(downloaded: int, total: int, speed: float) -> None:
                self._check_cancelled()
                dl_pct = min(downloaded / total, 1.0) if total > 0 else 0.0
                pct = 12 + int(dl_pct * 8)
                self._update_progress(
                    run,
                    phase="download",
                    message=f"Downloading {slug}",
                    percent=pct,
                    processed_files=0,
                    total_files=0,
                    downloaded_bytes=downloaded,
                    total_bytes=total,
                    download_speed=speed,
                )

            payload = self.kaggle_client.fetch_dataset(
                slug=slug,
                output_dir=dataset_dir,
                selected_files=selected_files_requested,
                progress_callback=_on_download_progress,
            )
            dataset = self._upsert_dataset(payload, source=source, sample_schema=sample_schema)
            run.dataset_id = dataset.id
            run.source = source
            self.db.commit()

            csv_files = sorted(payload.extracted_dir.rglob("*.csv"))
            if selected_files_requested:
                selected_raw = {str(item) for item in selected_files_requested}
                selected_base = {Path(str(item)).name for item in selected_files_requested}
                filtered_csv: list[Path] = []
                for path in csv_files:
                    rel_path = path.relative_to(payload.extracted_dir).as_posix()
                    if path.name in selected_base or rel_path in selected_raw:
                        filtered_csv.append(path)
                csv_files = filtered_csv
            processed_files: list[dict[str, Any]] = []
            warnings: list[str] = []
            if selected_files_requested and not csv_files:
                warnings.append("No CSV files found in selected files.")
            total_files = len(csv_files)
            self._update_progress(
                run,
                phase="ingest",
                message=f"Processing files (0/{total_files})",
                percent=20 if total_files else 90,
                processed_files=0,
                total_files=total_files,
            )

            for idx, csv_path in enumerate(csv_files, start=1):
                self._check_cancelled()
                start_percent = 20 + int(((idx - 1) / max(total_files, 1)) * 70)
                end_percent = 20 + int((idx / max(total_files, 1)) * 70)
                self._update_progress(
                    run,
                    phase="ingest",
                    message=f"Processing {csv_path.name} ({idx}/{total_files})",
                    percent=max(20, min(start_percent, 95)),
                    processed_files=idx - 1,
                    total_files=total_files,
                )

                def _file_progress(
                    stage: str,
                    current: int,
                    total: int,
                    message: str | None = None,
                ) -> None:
                    self._check_cancelled()
                    safe_total = max(total, 1)
                    ratio = max(0.0, min(float(current) / float(safe_total), 1.0))
                    if stage == "read":
                        stage_progress = 0.10 * ratio
                    elif stage == "write":
                        stage_progress = 0.10 + 0.75 * ratio
                    elif stage == "profile":
                        stage_progress = 0.85 + 0.15 * ratio
                    elif stage == "done":
                        stage_progress = 1.0
                    else:
                        stage_progress = ratio

                    pct = start_percent + int((end_percent - start_percent) * stage_progress)
                    self._update_progress(
                        run,
                        phase="ingest",
                        message=message or f"Processing {csv_path.name} ({idx}/{total_files})",
                        percent=max(20, min(pct, 95)),
                        processed_files=idx - 1,
                        total_files=total_files,
                    )

                try:
                    processed_files.append(
                        self._process_csv(
                            dataset=dataset,
                            sample_schema=sample_schema,
                            ingestion_mode=ingestion_mode,
                            csv_path=csv_path,
                            sample_rows=run.sample_rows_requested,
                            sample_seed=run.sample_seed,
                            progress_callback=_file_progress,
                        )
                    )
                except Exception as exc:  # noqa: BLE001
                    warnings.append(f"{csv_path.name}: {exc}")
                processed_count = idx
                self._update_progress(
                    run,
                    phase="ingest",
                    message=f"Processed files ({processed_count}/{total_files})",
                    percent=max(20, min(end_percent, 95)),
                    processed_files=processed_count,
                    total_files=total_files,
                )

            run.status = "completed"
            run.completed_at = datetime.now(timezone.utc)
            details = run.details.copy() if isinstance(run.details, dict) else {}
            details.update(
                {
                    "dataset_slug": slug,
                    "source": source,
                    "sample_schema": sample_schema,
                    "ingestion_mode": ingestion_mode,
                    "selected_files": selected_files_requested or [],
                    "download_dir": str(payload.extracted_dir),
                    "csv_file_count": len(csv_files),
                    "processed_files": processed_files,
                    "warnings": warnings,
                    "progress": {
                        "phase": "completed",
                        "message": "Ingestion completed",
                        "percent": 100,
                        "processed_files": len(csv_files),
                        "total_files": len(csv_files),
                    },
                }
            )
            run.details = details
            self.db.commit()
        except IngestionCancelled:
            run.status = "failed"
            run.completed_at = datetime.now(timezone.utc)
            run.error_message = "Cancelled by user"
            details = run.details.copy() if isinstance(run.details, dict) else {}
            progress = details.get("progress") if isinstance(details.get("progress"), dict) else {}
            details["progress"] = {
                "phase": "failed",
                "message": "Ingestion cancelled by user",
                "percent": int((progress or {}).get("percent", 0)),
                "processed_files": int((progress or {}).get("processed_files", 0)),
                "total_files": int((progress or {}).get("total_files", 0)),
            }
            run.details = details
            self.db.commit()
        except Exception as exc:  # noqa: BLE001
            run.status = "failed"
            run.completed_at = datetime.now(timezone.utc)
            run.error_message = str(exc)
            details = run.details.copy() if isinstance(run.details, dict) else {}
            progress = details.get("progress") if isinstance(details.get("progress"), dict) else {}
            details["progress"] = {
                "phase": "failed",
                "message": f"Ingestion failed: {exc}",
                "percent": int((progress or {}).get("percent", 0)),
                "processed_files": int((progress or {}).get("processed_files", 0)),
                "total_files": int((progress or {}).get("total_files", 0)),
            }
            run.details = details
            self.db.commit()

    def _update_progress(
        self,
        run: IngestionRun,
        *,
        phase: str,
        message: str,
        percent: int,
        processed_files: int,
        total_files: int,
        downloaded_bytes: int | None = None,
        total_bytes: int | None = None,
        download_speed: float | None = None,
    ) -> None:
        details = run.details.copy() if isinstance(run.details, dict) else {}
        progress: dict[str, Any] = {
            "phase": phase,
            "message": message,
            "percent": max(0, min(int(percent), 100)),
            "processed_files": max(0, int(processed_files)),
            "total_files": max(0, int(total_files)),
        }
        if downloaded_bytes is not None:
            progress["downloaded_bytes"] = downloaded_bytes
        if total_bytes is not None:
            progress["total_bytes"] = total_bytes
        if download_speed is not None:
            progress["download_speed"] = round(download_speed, 1)
        details["progress"] = progress
        run.details = details
        self.db.commit()

    def _upsert_dataset(self, payload: Any, source: str, sample_schema: str) -> Dataset:
        dataset = self.db.execute(select(Dataset).where(Dataset.slug == payload.slug)).scalar_one_or_none()
        if not dataset:
            dataset = Dataset(slug=payload.slug)
            self.db.add(dataset)

        dataset.source = source
        dataset.sample_schema = sample_schema
        dataset.title = payload.title
        dataset.owner_slug = payload.owner_slug
        dataset.url = payload.url
        dataset.description = payload.subtitle
        dataset.license_name = payload.license_name
        dataset.kaggle_last_updated = self._coerce_datetime(payload.last_updated)
        dataset.last_synced_at = datetime.now(timezone.utc)
        self.db.commit()
        self.db.refresh(dataset)
        return dataset

    def _process_csv(
        self,
        dataset: Dataset,
        sample_schema: str,
        ingestion_mode: str,
        csv_path: Path,
        sample_rows: int,
        sample_seed: int,
        progress_callback: Callable[[str, int, int, str | None], None] | None = None,
    ) -> dict[str, Any]:
        if progress_callback:
            progress_callback("read", 0, 1, f"Reading {csv_path.name}")
        raw_df = pd.read_csv(csv_path, low_memory=False)
        normalized_df = raw_df.copy()
        if progress_callback:
            progress_callback("read", 1, 1, f"Read {csv_path.name}")

        normalized_df.columns = self._normalized_columns(normalized_df.columns.tolist())

        total_rows = len(normalized_df)
        if ingestion_mode == "full":
            sampled_df = normalized_df.copy()
        else:
            sampled_df = self._sample_dataframe(normalized_df, sample_rows, sample_seed)
        sampled_rows = len(sampled_df)

        # Keep physical table names concise: schema already scopes source/dataset context.
        table_name = sanitize_sql_identifier(csv_path.stem, max_len=63)
        legacy_table_name = sanitize_sql_identifier(
            f"{dataset.slug.replace('/', '_')}_{csv_path.stem}",
            max_len=55,
        )

        sampled_df = sampled_df.copy()
        sampled_df["_dataset_slug"] = dataset.slug
        sampled_df["_resource_name"] = csv_path.name
        sampled_df["_ingested_at"] = datetime.now(timezone.utc)
        write_total = max(len(sampled_df), 1)
        if progress_callback:
            progress_callback("write", 0, write_total, f"Loading {csv_path.name} into {sample_schema}.{table_name}")
        self._write_dataframe(
            sampled_df,
            sample_schema=sample_schema,
            table_name=table_name,
            row_progress_callback=(
                (lambda written, total: progress_callback("write", written, total, None))
                if progress_callback
                else None
            ),
        )
        if progress_callback:
            progress_callback("write", write_total, write_total, f"Loaded {csv_path.name}")
        if legacy_table_name != table_name:
            self.db.execute(
                text(f"DROP TABLE IF EXISTS {self._quote_ident(sample_schema)}.{self._quote_ident(legacy_table_name)}")
            )

        dataset_file = self.db.execute(
            select(DatasetFile).where(
                DatasetFile.dataset_id == dataset.id,
                DatasetFile.file_name == csv_path.name,
            )
        ).scalar_one_or_none()
        if not dataset_file:
            dataset_file = DatasetFile(dataset_id=dataset.id, file_name=csv_path.name)
            self.db.add(dataset_file)
            self.db.flush()
        else:
            # Naming strategy changed from long prefixed table names to concise file-stem names.
            # Remove stale physical table to keep schema clean when the target table name changes.
            old_table_name = (dataset_file.table_name or "").strip()
            if old_table_name and old_table_name != table_name:
                self.db.execute(
                    text(f"DROP TABLE IF EXISTS {self._quote_ident(sample_schema)}.{self._quote_ident(old_table_name)}")
                )

        dataset_file.file_format = "csv"
        dataset_file.file_size_bytes = csv_path.stat().st_size
        dataset_file.table_schema = sample_schema
        dataset_file.total_rows = total_rows
        dataset_file.sampled_rows = sampled_rows
        dataset_file.table_name = table_name
        dataset_file.sha256 = file_sha256(csv_path)
        self.db.flush()

        self.db.execute(delete(ColumnProfile).where(ColumnProfile.dataset_file_id == dataset_file.id))
        if progress_callback:
            progress_callback("profile", 0, 1, f"Profiling columns for {csv_path.name}")
        profile_df = normalized_df if total_rows <= 50000 else normalized_df.sample(n=50000, random_state=42)
        profile_rows = len(profile_df)
        for col_name in normalized_df.columns:
            col = profile_df[col_name]
            null_ratio = float(col.isna().mean()) if profile_rows > 0 else None
            distinct_ratio = float(col.nunique(dropna=True) / profile_rows) if profile_rows > 0 else None
            non_null = col.dropna()

            min_value: str | None = None
            max_value: str | None = None
            sample_values: list[str] | None = None

            if not non_null.empty:
                sample_values = [str(x)[:200] for x in non_null.astype(str).drop_duplicates().head(5).tolist()]
                try:
                    min_value = str(non_null.min())[:500]
                    max_value = str(non_null.max())[:500]
                except Exception:  # noqa: BLE001
                    min_value = None
                    max_value = None

            dtype = str(col.dtype)
            profile = ColumnProfile(
                dataset_file_id=dataset_file.id,
                column_name=col_name,
                inferred_dtype=dtype,
                suggested_sql_type=infer_sql_type(dtype),
                null_ratio=null_ratio,
                distinct_ratio=distinct_ratio,
                min_value=min_value,
                max_value=max_value,
                sample_values=sample_values,
            )
            self.db.add(profile)

        self.db.commit()
        if progress_callback:
            progress_callback("profile", 1, 1, f"Profiled {csv_path.name}")
            progress_callback("done", 1, 1, None)

        return {
            "file_name": csv_path.name,
            "table_schema": sample_schema,
            "table_name": table_name,
            "ingestion_mode": ingestion_mode,
            "total_rows": total_rows,
            "sampled_rows": sampled_rows,
        }

    def _write_dataframe(
        self,
        df: pd.DataFrame,
        *,
        sample_schema: str,
        table_name: str,
        row_progress_callback: Callable[[int, int], None] | None = None,
    ) -> None:
        engine = self.db.get_bind()
        backend = self.settings.normalized_backend

        if backend != "postgres":
            self._check_cancelled()
            df.to_sql(
                name=table_name,
                con=engine,
                schema=sample_schema,
                if_exists="replace",
                index=False,
                chunksize=5000,
                method="multi",
            )
            if row_progress_callback:
                row_progress_callback(len(df), max(len(df), 1))
            return

        # Fast path for Postgres: create table with pandas, then bulk load via psycopg3 COPY.
        self._check_cancelled()
        df.head(0).to_sql(
            name=table_name,
            con=engine,
            schema=sample_schema,
            if_exists="replace",
            index=False,
        )

        if df.empty:
            if row_progress_callback:
                row_progress_callback(0, 1)
            return

        quoted_schema = self._quote_ident(sample_schema)
        quoted_table = self._quote_ident(table_name)
        quoted_cols = ", ".join(self._quote_ident(str(col)) for col in df.columns)
        copy_sql = (
            f"COPY {quoted_schema}.{quoted_table} ({quoted_cols}) "
            "FROM STDIN WITH (FORMAT CSV, HEADER FALSE, NULL '\\N')"
        )

        chunk_size = 50000
        total_rows = len(df)
        if row_progress_callback:
            row_progress_callback(0, total_rows)
        with engine.begin() as conn:
            raw_conn = conn.connection.driver_connection
            with raw_conn.cursor() as cursor:
                with cursor.copy(copy_sql) as copy:
                    for start in range(0, len(df), chunk_size):
                        self._check_cancelled()
                        chunk = df.iloc[start : start + chunk_size]
                        buf = io.StringIO()
                        chunk.to_csv(
                            buf,
                            index=False,
                            header=False,
                            na_rep="\\N",
                            lineterminator="\n",
                        )
                        copy.write(buf.getvalue())
                        if row_progress_callback:
                            written = min(start + len(chunk), total_rows)
                            row_progress_callback(written, total_rows)

    @staticmethod
    def _sample_dataframe(df: pd.DataFrame, sample_rows: int, sample_seed: int) -> pd.DataFrame:
        if sample_rows <= 0:
            return df.copy()
        if len(df) <= sample_rows:
            return df.copy()
        return df.sample(n=sample_rows, random_state=sample_seed)

    @staticmethod
    def _normalized_columns(columns: list[Any]) -> list[str]:
        normalized: list[str] = []
        seen: dict[str, int] = {}
        for raw_name in columns:
            base = sanitize_sql_identifier(str(raw_name), max_len=50)
            count = seen.get(base, 0)
            seen[base] = count + 1
            if count == 0:
                normalized.append(base)
            else:
                suffix = f"_{count + 1}"
                normalized.append((base[: (50 - len(suffix))] + suffix).strip("_"))
        return normalized

    @staticmethod
    def _quote_ident(value: str) -> str:
        return '"' + value.replace('"', '""') + '"'

    @staticmethod
    def _coerce_datetime(value: Any) -> datetime | None:
        if value is None:
            return None
        if isinstance(value, datetime):
            return value
        try:
            return pd.to_datetime(value, utc=True).to_pydatetime()
        except Exception:  # noqa: BLE001
            return None
