from __future__ import annotations

import os
import json
import threading
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from app.core.config import get_settings

DownloadProgressCallback = Callable[[int, int, float], None]
"""(downloaded_bytes, total_bytes, speed_bytes_per_sec) -> None"""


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
        config_dir_resolved = str(config_dir.resolve())
        kaggle_json_path = config_dir / "kaggle.json"

        if self.settings.kaggle_username and self.settings.kaggle_key:
            os.environ["KAGGLE_CONFIG_DIR"] = config_dir_resolved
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
        else:
            os.environ.pop("KAGGLE_USERNAME", None)
            os.environ.pop("KAGGLE_KEY", None)
            if os.environ.get("KAGGLE_CONFIG_DIR") == config_dir_resolved:
                os.environ.pop("KAGGLE_CONFIG_DIR", None)
            if kaggle_json_path.exists():
                kaggle_json_path.unlink()

        from kaggle.api.kaggle_api_extended import KaggleApi

        self.api = KaggleApi()
        self.api.authenticate()
        self._configured = True

    @staticmethod
    def _serialize_dataset_files(dataset_files: Any) -> list[dict[str, Any]]:
        files: list[dict[str, Any]] = []
        for file_obj in getattr(dataset_files, "files", []) or []:
            name = getattr(file_obj, "name", None)
            if not name:
                continue
            raw_creation = getattr(file_obj, "creationDate", None) or getattr(file_obj, "creation_date", None)
            creation_date = raw_creation.isoformat() if hasattr(raw_creation, "isoformat") else (str(raw_creation) if raw_creation else None)
            files.append(
                {
                    "name": name,
                    "total_bytes": getattr(file_obj, "total_bytes", None) or getattr(file_obj, "totalBytes", None),
                    "creation_date": creation_date,
                }
            )
        return files

    @staticmethod
    def _download_with_retry(fn: Any, max_retries: int = 3) -> Any:
        for attempt in range(max_retries):
            try:
                return fn()
            except (BrokenPipeError, ConnectionError, OSError) as exc:
                if attempt == max_retries - 1:
                    raise
                wait = 2 ** attempt
                time.sleep(wait)

    def list_dataset_files(self, slug: str) -> list[dict[str, Any]]:
        self._configure_credentials()
        dataset_files = self.api.dataset_list_files(slug)
        return self._serialize_dataset_files(dataset_files)

    @staticmethod
    def _dir_size(path: Path) -> int:
        total = 0
        try:
            for entry in path.rglob("*"):
                if entry.is_file():
                    try:
                        total += entry.stat().st_size
                    except OSError:
                        pass
        except OSError:
            pass
        return total

    def _monitor_download(
        self,
        output_dir: Path,
        total_bytes: int,
        callback: DownloadProgressCallback,
        stop_event: threading.Event,
    ) -> None:
        start_time = time.monotonic()
        prev_bytes = 0
        prev_time = start_time
        while not stop_event.wait(timeout=0.8):
            downloaded = self._dir_size(output_dir)
            now = time.monotonic()
            dt = now - prev_time
            speed = (downloaded - prev_bytes) / dt if dt > 0 else 0.0
            prev_bytes = downloaded
            prev_time = now
            callback(downloaded, total_bytes, speed)

    @staticmethod
    def _resolve_selected_download_path(output_dir: Path, requested_name: str) -> Path | None:
        requested_path = Path(requested_name)
        candidates = [
            output_dir / requested_path,
            output_dir / requested_path.name,
            output_dir / f"{requested_path.name}.zip",
            output_dir / f"{requested_path.stem}.zip",
        ]
        for candidate in candidates:
            if candidate.is_file():
                return candidate

        nested_matches = list(output_dir.rglob(requested_path.name))
        if nested_matches:
            return nested_matches[0]
        nested_zip_matches = list(output_dir.rglob(f"{requested_path.name}.zip"))
        if nested_zip_matches:
            return nested_zip_matches[0]
        return None

    @staticmethod
    def _extract_selected_zip_in_place(downloaded_path: Path, output_dir: Path, requested_name: str) -> None:
        if not downloaded_path.is_file() or not zipfile.is_zipfile(downloaded_path):
            return

        requested_path = Path(requested_name)
        target_path = output_dir / requested_path
        target_path.parent.mkdir(parents=True, exist_ok=True)
        temp_target_path = target_path.with_name(f".{target_path.name}.tmp")
        write_path = temp_target_path if downloaded_path == target_path else target_path

        with zipfile.ZipFile(downloaded_path) as archive:
            members = [info for info in archive.infolist() if not info.is_dir()]
            if not members:
                return

            preferred = None
            for info in members:
                member_name = Path(info.filename).as_posix()
                if member_name == requested_path.as_posix() or Path(info.filename).name == requested_path.name:
                    preferred = info
                    break
            if preferred is None:
                preferred = members[0]

            with archive.open(preferred) as source, write_path.open("wb") as dest:
                while True:
                    chunk = source.read(1024 * 1024)
                    if not chunk:
                        break
                    dest.write(chunk)

        if write_path != target_path:
            write_path.replace(target_path)
        if downloaded_path != target_path and downloaded_path.exists():
            downloaded_path.unlink()

    def fetch_dataset(
        self,
        slug: str,
        output_dir: Path,
        selected_files: list[str] | None = None,
        progress_callback: DownloadProgressCallback | None = None,
    ) -> KaggleDatasetPayload:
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
        files = self._serialize_dataset_files(dataset_files)
        available_names = {item["name"] for item in files if item.get("name")}

        total_bytes = sum(f.get("total_bytes") or 0 for f in files)
        if selected_files:
            selected_set = set(selected_files)
            total_bytes = sum(
                f.get("total_bytes") or 0
                for f in files
                if f.get("name") in selected_set
            )

        stop_event = threading.Event()
        monitor_thread = None
        if progress_callback and total_bytes > 0:
            progress_callback(0, total_bytes, 0.0)
            monitor_thread = threading.Thread(
                target=self._monitor_download,
                args=(output_dir, total_bytes, progress_callback, stop_event),
                daemon=True,
            )
            monitor_thread.start()

        try:
            if selected_files:
                missing = sorted({name for name in selected_files if name not in available_names})
                if missing:
                    raise ValueError(f"Selected files are not available in dataset: {', '.join(missing[:8])}")
                for file_name in selected_files:
                    self._download_with_retry(
                        lambda fn=file_name: self.api.dataset_download_file(
                            slug, file_name=fn, path=str(output_dir), force=True, quiet=True,
                        )
                    )
                    downloaded_path = self._resolve_selected_download_path(output_dir, file_name)
                    if downloaded_path:
                        self._extract_selected_zip_in_place(downloaded_path, output_dir, file_name)
            else:
                self._download_with_retry(
                    lambda: self.api.dataset_download_files(
                        slug, path=str(output_dir), force=True, quiet=True, unzip=True,
                    )
                )
        finally:
            stop_event.set()
            if monitor_thread:
                monitor_thread.join(timeout=2)

        if progress_callback and total_bytes > 0:
            final_size = self._dir_size(output_dir)
            progress_callback(final_size, total_bytes, 0.0)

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
