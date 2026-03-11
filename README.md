# Kaggle2DB

[English](./README.md) | [简体中文](./README.zh-CN.md)

Kaggle2DB is a local-first web app that ingests Kaggle datasets into PostgreSQL or DuckDB, profiles CSV structure, and exposes metadata + table preview in a simple UI.

## Features
- Ingest by Kaggle URL or slug (`owner/dataset`).
- Storage backend selection at first run:
  - PostgreSQL (Docker/local)
  - DuckDB (single local file)
- Ingestion modes:
  - `sample`: N rows per file
  - `full`: full dataset
- Optional file-level selection in ingestion stage (`Load Files`) to download/ingest only chosen files.
- Required target schema per ingestion run.
- Duplicate ingestion detection with update confirmation.
- Dataset explorer with:
  - dataset metadata
  - table list
  - column profiling
  - row preview
- Kaggle credentials managed in UI (`/settings`) and synced to `.env`.

## Tech Stack
- FastAPI + Jinja templates
- SQLAlchemy
- Pandas
- PostgreSQL / DuckDB
- Docker Compose (optional for local Postgres)

## Quick Start

### 1. Clone and install
```bash
git clone <your-repo-url>
cd Kaggle2DB
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

### 2. Start database (optional if you choose Postgres)
```bash
docker compose up -d postgres
```

Optional pgAdmin:
```bash
docker compose --profile tools up -d pgadmin
```

Default ports:
- App: `18000`
- Postgres: `55432`
- pgAdmin: `55050`

### 3. Run app
```bash
uvicorn app.main:app --host 0.0.0.0 --port 18000
```

Open:
- `http://localhost:18000`

### 3b. Run app in Docker (recommended for sharing/demo)
```bash
docker compose up -d --build app
```

Open:
- `http://localhost:18080` (configurable by `APP_DOCKER_PORT`)

### 4. First run setup
Open `http://localhost:18000/setup-storage`:
- Choose `postgres` and fill host/port/db/user/password
- or choose `duckdb` and set local file path

### 5. Configure Kaggle credentials
Option A: UI at `http://localhost:18000/settings`  
Option B: set in `.env`
```env
KAGGLE_USERNAME=your_username
KAGGLE_KEY=your_key
```

### 6. Test with sample datasets
- `https://www.kaggle.com/datasets/olistbr/marketing-funnel-olist`
- `https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce`

## Main Pages
- `/` Process
- `/ingestions` New ingestion + run progress
- `/datasets` Dataset catalog
- `/explorer` Schema/table/row explorer
- `/settings` Kaggle source settings
- `/setup-storage` Storage backend setup

## API (Core)
- `GET /api/health`
- `GET /api/storage/status`
- `PUT /api/storage/config`
- `GET /api/kaggle/files?dataset_ref=...`
- `POST /api/ingestions`
- `GET /api/runs`
- `DELETE /api/runs`
- `POST /api/runs/{run_id}/cancel`
- `GET /api/datasets`
- `GET /api/datasets/{dataset_id}`
- `GET /api/datasets/{dataset_id}/preview?file_id=...`
- `DELETE /api/schemas/{schema_name}`
- `GET /api/db/catalog`
- `GET /api/db/preview?schema=...&table=...&limit=...`
- `GET /api/settings/kaggle`
- `PUT /api/settings/kaggle`

## Latest Bug-Fix Review (2026-03-11)
The following issues from the full coding review were fixed:
- Security: `GET /api/storage/status` no longer exposes plaintext Postgres password; response now includes `postgres_password_set` for UI state.
- Validation: ingestion creation now rejects unsupported/non-Kaggle dataset references up front.
- SQL safety: dataset preview validates and safely quotes table identifiers before query execution.
- Concurrency: run-cancel state is synchronized with a lock to avoid race conditions between request and worker threads.
- Credential hygiene: Kaggle client clears managed local credential artifacts/env vars when credentials are removed.

Verification performed:
- `python3 -m compileall -q app` (pass)
- FastAPI import/route smoke check (pass)
- `GET /api/storage/status` smoke check confirms redacted password field (pass)
- `pytest -q` currently reports no test files in this repository

## Data Model Overview
- `meta.datasets`: dataset-level metadata
- `meta.dataset_files`: file-level metadata
- `meta.columns`: column profile metadata
- `meta.ingestion_runs`: run tracking, progress, errors
- `<target_schema>.*`: ingested data tables for each ingestion

## Publish to GitHub
If this folder is not a git repo yet:
```bash
git init
git add .
git commit -m "Initial commit: Kaggle2DB"
git branch -M main
git remote add origin https://github.com/<your-user>/<your-repo>.git
git push -u origin main
```

If you already have a repo:
```bash
git add .
git commit -m "Update docs and project metadata"
git push
```

## License
MIT. See `LICENSE`.
