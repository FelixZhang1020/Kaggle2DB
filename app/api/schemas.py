from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, model_validator
from pydantic.config import ConfigDict


class IngestionCreate(BaseModel):
    dataset_ref: str = Field(..., description="Kaggle dataset URL or owner/dataset slug")
    target_schema: str = Field(
        ...,
        min_length=1,
        max_length=63,
        pattern=r"^[a-z_][a-z0-9_]*$",
        description="Required Postgres schema name for ingested data (lowercase snake_case)",
    )
    ingestion_mode: Literal["sample", "full"] = Field(
        default="sample",
        description="Use 'full' for all rows or 'sample' for limited rows per file",
    )
    sample_rows: int | None = Field(default=None, ge=10, le=100000)
    sample_seed: int = Field(default=42)
    selected_files: list[str] | None = Field(
        default=None,
        description="Optional list of dataset file names to download/ingest. If omitted, all files are used.",
    )
    force_update: bool = Field(default=False, description="Allow re-ingestion when dataset already exists")

    @model_validator(mode="after")
    def validate_sample_requirements(self) -> "IngestionCreate":
        if self.ingestion_mode == "sample" and self.sample_rows is None:
            raise ValueError("sample_rows is required when ingestion_mode is 'sample'")
        if self.selected_files is not None:
            cleaned = []
            seen: set[str] = set()
            for raw in self.selected_files:
                value = str(raw or "").strip()
                if not value or value in seen:
                    continue
                seen.add(value)
                cleaned.append(value)
            if not cleaned:
                raise ValueError("selected_files cannot be empty when provided")
            if len(cleaned) > 500:
                raise ValueError("selected_files cannot exceed 500 entries")
            self.selected_files = cleaned
        return self


class IngestionRunOut(BaseModel):
    id: int
    dataset_id: int | None
    source: str
    dataset_ref: str
    target_schema: str
    ingestion_mode: str
    status: str
    sample_rows_requested: int
    sample_seed: int
    started_at: datetime | None
    completed_at: datetime | None
    error_message: str | None
    details: dict | None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class DatasetOut(BaseModel):
    id: int
    source: str
    sample_schema: str | None
    slug: str
    title: str | None
    owner_slug: str | None
    url: str | None
    license_name: str | None
    kaggle_last_updated: datetime | None
    last_synced_at: datetime

    model_config = ConfigDict(from_attributes=True)


class KaggleSettingsUpdate(BaseModel):
    username: str = ""
    key: str | None = None


class KaggleSettingsOut(BaseModel):
    username: str
    has_key: bool
    key_preview: str


class StorageConfigUpdate(BaseModel):
    backend: Literal["postgres", "duckdb"]
    postgres_host: str | None = None
    postgres_port: int | None = None
    postgres_db: str | None = None
    postgres_user: str | None = None
    postgres_password: str | None = None
    duckdb_path: str | None = None


class StorageStatusOut(BaseModel):
    configured: bool
    initialized: bool
    backend: str
    postgres_host: str
    postgres_port: int
    postgres_db: str
    postgres_user: str
    postgres_password: str
    postgres_password_set: bool
    duckdb_path: str


class KaggleDatasetFileItem(BaseModel):
    name: str
    total_bytes: int | None = None
    creation_date: str | None = None


class KaggleDatasetFilesOut(BaseModel):
    slug: str
    files: list[KaggleDatasetFileItem]
