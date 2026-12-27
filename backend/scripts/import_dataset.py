"""CLI script to initialize the database and import the Twiggy Genie dataset."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

# Allow running directly as `python scripts/import_dataset.py` from backend/.
BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import configure_logging, get_settings  # noqa: E402
from app.core.database import SessionLocal, init_db  # noqa: E402
from app.services.data_importer import DatasetImportError, import_dataset  # noqa: E402

logger = logging.getLogger(__name__)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Initialize database tables and import Twiggy Genie dataset files.",
    )
    parser.add_argument(
        "--init-db-only",
        action="store_true",
        help="Only initialize database tables without importing records.",
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help="Directory containing restaurants.json and dishes.json.",
    )
    parser.add_argument(
        "--restaurants-file",
        type=str,
        default=None,
        help="Override restaurants JSON filename.",
    )
    parser.add_argument(
        "--dishes-file",
        type=str,
        default=None,
        help="Override dishes JSON filename.",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Rollback the entire transaction if any record is rejected.",
    )
    return parser


def main() -> int:
    args = build_parser().parse_args()
    settings = get_settings()
    configure_logging(settings.log_level)

    init_db()
    if args.init_db_only:
        print("Database initialized successfully.")
        return 0

    data_dir = args.data_dir.resolve() if args.data_dir else settings.data_dir
    restaurants_path = data_dir / (
        args.restaurants_file or settings.restaurants_filename
    )
    dishes_path = data_dir / (args.dishes_file or settings.dishes_filename)

    logger.info("Using dataset directory: %s", data_dir)

    with SessionLocal() as session:
        try:
            report = import_dataset(
                session,
                restaurants_path=restaurants_path,
                dishes_path=dishes_path,
                strict=args.strict,
            )
        except DatasetImportError as exc:
            logger.error("Import failed: %s", exc)
            print(f"ERROR: {exc}", file=sys.stderr)
            if exc.report is not None:
                print(exc.report.format_summary(), file=sys.stderr)
            return 1

    print(report.format_summary())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
