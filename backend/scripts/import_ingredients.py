"""Import additional curated data from one JSON file.

File format (every key optional):
    {"ingredients": [...], "aliases": [...], "assessments": [...]}
Record fields are the same as in data/*.json (see README, "Adding new ingredients").

Usage:  python scripts/import_ingredients.py --file my_ingredients.json
"""

import _bootstrap  # noqa: F401

import argparse
import json
from pathlib import Path

from app.core.database import SessionLocal, engine, missing_tables
from app.schemas.dataset import DatasetPayload
from app.services.import_service import import_dataset
from seed_db import print_counts, print_report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--file", type=Path, required=True)
    args = parser.parse_args()

    if missing_tables(engine):
        raise SystemExit("Database is not initialised. Run: python scripts/init_db.py")
    payload = DatasetPayload.model_validate(json.loads(args.file.read_text(encoding="utf-8")))
    with SessionLocal() as session:
        report = import_dataset(session, payload)
    print_report(report)
    print_counts()
    if report.errors:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
