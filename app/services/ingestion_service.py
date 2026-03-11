from __future__ import annotations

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


class IngestionService:
    def __init__(self, db: Session, kaggle_client: KaggleClient | None = None) -> None:
        self.db = db
        self.settings = get_settings()
        self.kaggle_client = kaggle_client or KaggleClient()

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
                message=f"Downloading dataset {slug} from Kaggle API (byte progress unavailable)",
                percent=12,
                processed_files=0,
                total_files=0,
            )
            payload = self.kaggle_client.fetch_dataset(slug=slug, output_dir=dataset_dir)
            dataset = self._upsert_dataset(payload, source=source, sample_schema=sample_schema)
            run.dataset_id = dataset.id
            run.source = source
            self.db.commit()

            csv_files = sorted(payload.extracted_dir.rglob("*.csv"))
            processed_files: list[dict[str, Any]] = []
            warnings: list[str] = []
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
                start_percent = 20 + int(((idx - 1) / max(total_files, 1)) * 70)
                self._update_progress(
                    run,
                    phase="ingest",
                    message=f"Processing {csv_path.name} ({idx}/{total_files})",
                    percent=max(20, min(start_percent, 95)),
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
                        )
                    )
                except Exception as exc:  # noqa: BLE001
                    warnings.append(f"{csv_path.name}: {exc}")
                processed_count = idx
                end_percent = 20 + int((processed_count / max(total_files, 1)) * 70)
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
        except Exception as exc:  # noqa: BLE001
            run.status = "failed"
            run.completed_at = datetime.now(timezone.utc)
            run.error_message = str(exc)
            details = run.details.copy() if isinstance(run.details, dict) else {}
            progress = details.get("progress") if isinstance(details.get("progress"), dict) else {}
            details["progress"] = {
                "phase": "failed",
                "message": f"Ingestion failed: {exc}",
                "percent": int(progress.get("percent", 0)),
                "processed_files": int(progress.get("processed_files", 0)),
                "total_files": int(progress.get("total_files", 0)),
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
    ) -> None:
        details = run.details.copy() if isinstance(run.details, dict) else {}
        details["progress"] = {
            "phase": phase,
            "message": message,
            "percent": max(0, min(int(percent), 100)),
            "processed_files": max(0, int(processed_files)),
            "total_files": max(0, int(total_files)),
        }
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
    ) -> dict[str, Any]:
        raw_df = pd.read_csv(csv_path, low_memory=False)
        if raw_df.empty:
            normalized_df = raw_df.copy()
        else:
            normalized_df = raw_df.copy()

        normalized_df.columns = self._normalized_columns(normalized_df.columns.tolist())

        total_rows = len(normalized_df)
        if ingestion_mode == "full":
            sampled_df = normalized_df.copy()
        else:
            sampled_df = self._sample_dataframe(normalized_df, sample_rows, sample_seed)
        sampled_rows = len(sampled_df)

        table_name = sanitize_sql_identifier(
            f"{dataset.slug.replace('/', '_')}_{csv_path.stem}",
            max_len=55,
        )

        sampled_df = sampled_df.copy()
        sampled_df["_dataset_slug"] = dataset.slug
        sampled_df["_resource_name"] = csv_path.name
        sampled_df["_ingested_at"] = datetime.now(timezone.utc)

        sampled_df.to_sql(
            name=table_name,
            con=self.db.get_bind(),
            schema=sample_schema,
            if_exists="replace",
            index=False,
            chunksize=2000,
            method="multi",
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

        dataset_file.file_format = "csv"
        dataset_file.file_size_bytes = csv_path.stat().st_size
        dataset_file.table_schema = sample_schema
        dataset_file.total_rows = total_rows
        dataset_file.sampled_rows = sampled_rows
        dataset_file.table_name = table_name
        dataset_file.sha256 = file_sha256(csv_path)
        self.db.flush()

        self.db.execute(delete(ColumnProfile).where(ColumnProfile.dataset_file_id == dataset_file.id))
        for col_name in normalized_df.columns:
            col = normalized_df[col_name]
            null_ratio = float(col.isna().mean()) if total_rows > 0 else None
            distinct_ratio = float(col.nunique(dropna=True) / total_rows) if total_rows > 0 else None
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

        return {
            "file_name": csv_path.name,
            "table_schema": sample_schema,
            "table_name": table_name,
            "ingestion_mode": ingestion_mode,
            "total_rows": total_rows,
            "sampled_rows": sampled_rows,
        }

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
    def _coerce_datetime(value: Any) -> datetime | None:
        if value is None:
            return None
        if isinstance(value, datetime):
            return value
        try:
            return pd.to_datetime(value, utc=True).to_pydatetime()
        except Exception:  # noqa: BLE001
            return None
