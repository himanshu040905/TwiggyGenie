#!/bin/sh
set -e

echo "Initializing Twiggy Genie database schema..."
python -c "from app.core.database import init_db; init_db()"

echo "Running idempotent dataset import..."
python scripts/import_dataset.py

exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"
