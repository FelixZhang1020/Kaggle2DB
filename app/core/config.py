from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "Kaggle2DB"
    app_host: str = "0.0.0.0"
    app_port: int = 18000

    storage_initialized: bool = False
    db_backend: str = ""
    duckdb_path: str = "./data/local/kaggle2db.duckdb"

    postgres_host: str = "localhost"
    postgres_port: int = 55432
    postgres_db: str = "kaggle2db"
    postgres_user: str = "kaggle2db"
    postgres_password: str = "kaggle2db"
    pgadmin_port: int = 55050

    kaggle_username: str | None = None
    kaggle_key: str | None = None

    data_root: str = "./data"
    default_sample_rows: int = 1000
    default_sample_seed: int = 42

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", case_sensitive=False)

    @property
    def postgres_url(self) -> str:
        return (
            f"postgresql+psycopg://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def normalized_backend(self) -> str:
        return (self.db_backend or "").strip().lower()

    @property
    def storage_configured(self) -> bool:
        return self.storage_initialized and self.normalized_backend in {"postgres", "duckdb"}


@lru_cache
def get_settings() -> Settings:
    return Settings()
