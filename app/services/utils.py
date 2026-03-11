from __future__ import annotations

import hashlib
import re
from pathlib import Path
from urllib.parse import urlparse


DATASET_URL_PATTERN = re.compile(r"^/datasets/(?P<owner>[\w\-\.]+)/(?P<name>[\w\-\.]+)")
NON_ALNUM = re.compile(r"[^a-zA-Z0-9_]+")


def parse_dataset_slug(dataset_ref: str) -> str:
    dataset_ref = dataset_ref.strip()
    if not dataset_ref:
        raise ValueError("Dataset reference is empty")

    if dataset_ref.startswith("http://") or dataset_ref.startswith("https://"):
        parsed = urlparse(dataset_ref)
        match = DATASET_URL_PATTERN.match(parsed.path)
        if not match:
            raise ValueError(f"Unsupported Kaggle dataset URL: {dataset_ref}")
        owner = match.group("owner")
        name = match.group("name")
        return f"{owner}/{name}"

    parts = dataset_ref.split("/")
    if len(parts) == 2 and all(parts):
        return dataset_ref

    raise ValueError("Dataset reference must be a Kaggle URL or owner/dataset slug")


def detect_source(dataset_ref: str) -> str:
    ref = dataset_ref.strip().lower()
    if "kaggle.com" in ref:
        return "kaggle"

    parts = dataset_ref.strip().split("/")
    if len(parts) == 2 and all(parts):
        return "kaggle"

    return "unknown"


def sanitize_sql_identifier(value: str, max_len: int = 60) -> str:
    normalized = NON_ALNUM.sub("_", value.strip().lower()).strip("_")
    if not normalized:
        normalized = "untitled"
    if normalized[0].isdigit():
        normalized = f"t_{normalized}"
    return normalized[:max_len]


def source_schema_name(source: str) -> str:
    return sanitize_sql_identifier(f"src_{source}", max_len=63)


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def infer_sql_type(pandas_dtype: str) -> str:
    dtype = pandas_dtype.lower()
    if "int" in dtype:
        return "bigint"
    if "float" in dtype:
        return "double precision"
    if "bool" in dtype:
        return "boolean"
    if "datetime" in dtype or "date" in dtype:
        return "timestamp"
    return "text"
