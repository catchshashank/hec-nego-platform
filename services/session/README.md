# Session service

FastAPI + Postgres. See [docs/session-api.md](../../docs/session-api.md) and
[docs/data-model.md](../../docs/data-model.md).

```bash
pip install -e ".[dev]"
pytest -q
uvicorn app.main:app --reload   # SQLite by default; set NEGO_DATABASE_URL for Postgres
```

Settings are environment variables prefixed `NEGO_` (see `app/config.py`).
