from __future__ import annotations

import os
from pathlib import Path

from dotenv import dotenv_values, set_key, unset_key

BASE_DIR = Path(__file__).resolve().parents[2]
ENV_PATH = BASE_DIR / ".env"


def _mask_key(value: str) -> str:
    if len(value) <= 8:
        return "*" * len(value)
    return f"{value[:4]}......{value[-4:]}"


def get_kaggle_settings() -> dict:
    values = dotenv_values(ENV_PATH) if ENV_PATH.exists() else {}
    username = (values.get("KAGGLE_USERNAME") or "").strip()
    key = (values.get("KAGGLE_KEY") or "").strip()
    return {
        "username": username,
        "has_key": bool(key),
        "key_preview": _mask_key(key) if key else "",
    }


def update_kaggle_settings(username: str, key: str | None) -> dict:
    ENV_PATH.touch(exist_ok=True)
    current = dotenv_values(ENV_PATH)

    username = username.strip()
    if key is None:
        key = (current.get("KAGGLE_KEY") or "").strip()
    else:
        key = key.strip()

    if username:
        set_key(ENV_PATH, "KAGGLE_USERNAME", username, quote_mode="never")
        os.environ["KAGGLE_USERNAME"] = username
    else:
        unset_key(ENV_PATH, "KAGGLE_USERNAME", quote_mode="never")
        os.environ.pop("KAGGLE_USERNAME", None)

    if key:
        set_key(ENV_PATH, "KAGGLE_KEY", key, quote_mode="never")
        os.environ["KAGGLE_KEY"] = key
    else:
        unset_key(ENV_PATH, "KAGGLE_KEY", quote_mode="never")
        os.environ.pop("KAGGLE_KEY", None)

    return get_kaggle_settings()
