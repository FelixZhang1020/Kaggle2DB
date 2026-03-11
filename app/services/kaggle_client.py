from __future__ import annotations

import os
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.core.config import get_settings


@dataclass
class KaggleDatasetPayload:
    slug: str
    url: str
    title: str | None
    owner_slug: str | None
    subtitle: str | None
    license_name: str | None
    last_updated: Any
    files: list[dict[str, Any]]
    extracted_dir: Path


class KaggleClient:
    def __init__(self) -> None:
        self.settings = get_settings()
        self.api: Any | None = None
        self._configured = False

    def _configure_credentials(self) -> None:
        if self._configured:
            return

        config_dir = Path(self.settings.data_root) / ".kaggle"
        config_dir.mkdir(parents=True, exist_ok=True)
        os.environ["KAGGLE_CONFIG_DIR"] = str(config_dir.resolve())
        kaggle_json_path = config_dir / "kaggle.json"

        if self.settings.kaggle_username and self.settings.kaggle_key:
            os.environ["KAGGLE_USERNAME"] = self.settings.kaggle_username
            os.environ["KAGGLE_KEY"] = self.settings.kaggle_key
            kaggle_json_path.write_text(
                json.dumps(
                    {
                        "username": self.settings.kaggle_username,
                        "key": self.settings.kaggle_key,
                    }
                ),
                encoding="utf-8",
            )
            kaggle_json_path.chmod(0o600)

        from kaggle.api.kaggle_api_extended import KaggleApi

        self.api = KaggleApi()
        self.api.authenticate()
        self._configured = True

    def fetch_dataset(self, slug: str, output_dir: Path) -> KaggleDatasetPayload:
        self._configure_credentials()

        output_dir.mkdir(parents=True, exist_ok=True)

        owner_slug, dataset_name = slug.split("/", 1)
        list_hit: Any | None = None
        metadata_payload: dict[str, Any] | None = None

        dataset_list = self.api.dataset_list(search=dataset_name, user=owner_slug, page=1)
        for item in dataset_list or []:
            if getattr(item, "ref", None) == slug:
                list_hit = item
                break

        try:
            meta_file = self.api.dataset_metadata(slug, str(output_dir))
            if meta_file:
                raw = json.loads(Path(meta_file).read_text(encoding="utf-8"))
                metadata_payload = json.loads(raw) if isinstance(raw, str) else raw
        except Exception:
            metadata_payload = None

        dataset_files = self.api.dataset_list_files(slug)

        self.api.dataset_download_files(
            slug,
            path=str(output_dir),
            force=True,
            quiet=False,
            unzip=True,
        )

        files: list[dict[str, Any]] = []
        for file_obj in getattr(dataset_files, "files", []) or []:
            files.append(
                {
                    "name": getattr(file_obj, "name", None),
                    "total_bytes": getattr(file_obj, "total_bytes", None) or getattr(file_obj, "totalBytes", None),
                    "creation_date": getattr(file_obj, "creationDate", None) or getattr(file_obj, "creation_date", None),
                }
            )

        licenses = (metadata_payload or {}).get("licenses") or []
        first_license = licenses[0] if licenses and isinstance(licenses[0], dict) else {}

        return KaggleDatasetPayload(
            slug=slug,
            url=f"https://www.kaggle.com/datasets/{slug}",
            title=(metadata_payload or {}).get("title") or getattr(list_hit, "title", None),
            owner_slug=owner_slug,
            subtitle=(metadata_payload or {}).get("subtitle"),
            license_name=first_license.get("name"),
            last_updated=(metadata_payload or {}).get("lastUpdated") or getattr(list_hit, "lastUpdated", None),
            files=files,
            extracted_dir=output_dir,
        )
