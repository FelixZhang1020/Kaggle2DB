from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Float, ForeignKey, Identity, Integer, JSON, String, Text, UniqueConstraint, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class Dataset(Base):
    __tablename__ = "datasets"
    __table_args__ = {"schema": "meta"}

    id: Mapped[int] = mapped_column(Integer, Identity(), primary_key=True)
    source: Mapped[str] = mapped_column(String(50), nullable=False, default="kaggle", server_default="kaggle")
    slug: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    sample_schema: Mapped[str | None] = mapped_column(String(63), nullable=True)
    title: Mapped[str | None] = mapped_column(String(500), nullable=True)
    owner_slug: Mapped[str | None] = mapped_column(String(255), nullable=True)
    url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    license_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    kaggle_last_updated: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_synced_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    files: Mapped[list[DatasetFile]] = relationship(back_populates="dataset", cascade="all, delete-orphan")
    runs: Mapped[list[IngestionRun]] = relationship(back_populates="dataset")


class DatasetFile(Base):
    __tablename__ = "dataset_files"
    __table_args__ = (
        UniqueConstraint("dataset_id", "file_name", name="uq_dataset_file_name"),
        {"schema": "meta"},
    )

    id: Mapped[int] = mapped_column(Integer, Identity(), primary_key=True)
    dataset_id: Mapped[int] = mapped_column(ForeignKey("meta.datasets.id", ondelete="CASCADE"), nullable=False)
    file_name: Mapped[str] = mapped_column(String(500), nullable=False)
    file_format: Mapped[str | None] = mapped_column(String(50), nullable=True)
    file_size_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    table_schema: Mapped[str | None] = mapped_column(String(63), nullable=True)
    table_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    total_rows: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sampled_rows: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    dataset: Mapped[Dataset] = relationship(back_populates="files")
    columns: Mapped[list[ColumnProfile]] = relationship(back_populates="dataset_file", cascade="all, delete-orphan")


class ColumnProfile(Base):
    __tablename__ = "columns"
    __table_args__ = (
        UniqueConstraint("dataset_file_id", "column_name", name="uq_dataset_column"),
        {"schema": "meta"},
    )

    id: Mapped[int] = mapped_column(Integer, Identity(), primary_key=True)
    dataset_file_id: Mapped[int] = mapped_column(ForeignKey("meta.dataset_files.id", ondelete="CASCADE"), nullable=False)
    column_name: Mapped[str] = mapped_column(String(255), nullable=False)
    inferred_dtype: Mapped[str | None] = mapped_column(String(100), nullable=True)
    suggested_sql_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    null_ratio: Mapped[float | None] = mapped_column(Float, nullable=True)
    distinct_ratio: Mapped[float | None] = mapped_column(Float, nullable=True)
    min_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    max_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    sample_values: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    dataset_file: Mapped[DatasetFile] = relationship(back_populates="columns")


class IngestionRun(Base):
    __tablename__ = "ingestion_runs"
    __table_args__ = {"schema": "meta"}

    id: Mapped[int] = mapped_column(Integer, Identity(), primary_key=True)
    dataset_id: Mapped[int | None] = mapped_column(ForeignKey("meta.datasets.id", ondelete="SET NULL"), nullable=True)
    source: Mapped[str] = mapped_column(String(50), nullable=False, default="kaggle", server_default="kaggle")
    dataset_ref: Mapped[str] = mapped_column(String(1000), nullable=False)
    target_schema: Mapped[str] = mapped_column(String(63), nullable=False, default="sample", server_default="sample")
    ingestion_mode: Mapped[str] = mapped_column(String(20), nullable=False, default="sample", server_default="sample")
    status: Mapped[str] = mapped_column(String(50), nullable=False, default="queued")
    sample_rows_requested: Mapped[int] = mapped_column(Integer, nullable=False, default=1000)
    sample_seed: Mapped[int] = mapped_column(Integer, nullable=False, default=42)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    details: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    dataset: Mapped[Dataset | None] = relationship(back_populates="runs")
