# Contributing to Kaggle2DB

Thanks for contributing.

## Local setup
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Optional Postgres:
```bash
docker compose up -d postgres
```

Run app:
```bash
uvicorn app.main:app --host 0.0.0.0 --port 18000
```

## Development guidelines
- Keep changes focused and minimal.
- Preserve existing API contracts unless intentionally versioned.
- Update README for behavior/config changes.
- Keep UI changes responsive for desktop and mobile.

## Before opening a PR
- Run:
```bash
python3 -m compileall app
```
- Verify key pages:
  - `/ingestions`
  - `/datasets`
  - `/explorer`
  - `/settings`
- If storage or ingestion behavior changed, include reproduction steps in PR.

## Commit message style
- Use concise, imperative messages.
- Example:
  - `Improve explorer table width behavior`
  - `Add storage setup summary endpoint`

## Pull request checklist
- What changed and why
- Screenshots for UI changes
- Any migration/manual steps
- Known limitations
