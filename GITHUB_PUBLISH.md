# GitHub Publish Pack

Use this file when creating the repository on GitHub.

## Repository name
`Kaggle2DB`

## Suggested description
Ingest Kaggle datasets into local PostgreSQL or DuckDB with schema profiling, metadata tracking, and web-based data exploration.

## Suggested topics
`kaggle` `postgresql` `duckdb` `fastapi` `data-ingestion` `data-engineering` `dataset-management` `docker`

## Suggested website/demo link
- If you host a demo, put the URL in repository "Website".
- If local only, leave empty.

## Initial release title
`v0.1.0 - Initial public release`

## Initial release notes
- Supports Kaggle URL/slug ingestion
- Supports Postgres and DuckDB backends
- Includes run progress tracking
- Includes dataset catalog and schema explorer
- Includes Kaggle credential management via UI

## Pre-publish checklist
- [ ] Ensure `.env` is not committed
- [ ] Verify Docker/Postgres ports in README are correct
- [ ] Run `python3 -m compileall app`
- [ ] Add screenshots for `/ingestions`, `/datasets`, `/explorer`
- [ ] Confirm `LICENSE` and `CONTRIBUTING.md` are present
