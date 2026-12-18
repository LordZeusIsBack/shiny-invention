"""Seed the database from data/ingredients.json, aliases.json and assessments.json.

Usage:  python scripts/seed_db.py [--data-dir data]
Repeatable: existing records are updated or skipped, never duplicated. Screening history is untouched.
"""

import _bootstrap  # noqa: F401

import argparse
from pathlib import Path

from sqlalchemy import func, select

from app.core.database import SessionLocal, engine, missing_tables
from app.models import Ingredient, IngredientAlias, IngredientAssessment
from app.schemas.dataset import ImportReport
from app.services.import_service import import_dataset, load_data_dir


def print_report(report: ImportReport) -> None:
    print(f"{'table':<12}{'inserted':>10}{'updated':>10}{'skipped':>10}{'invalid':>10}")
    for name in ("ingredients", "aliases", "assessments"):
        t = getattr(report, name)
        print(f"{name:<12}{t.inserted:>10}{t.updated:>10}{t.skipped:>10}{t.invalid:>10}")
    for error in report.errors:
        print("  invalid:", error)


def print_counts() -> None:
    with SessionLocal() as session:
        counts = {m.__tablename__: session.scalar(select(func.count()).select_from(m))
                  for m in (Ingredient, IngredientAlias, IngredientAssessment)}
        status = dict(session.execute(
            select(Ingredient.assessment_status, func.count()).group_by(Ingredient.assessment_status)
        ).all())
    print("Totals:", counts)
    print("Ingredient assessment_status:", status)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=_bootstrap.ROOT / "data")
    args = parser.parse_args()

    if missing_tables(engine):
        raise SystemExit("Database is not initialised. Run: python scripts/init_db.py")
    with SessionLocal() as session:
        report = import_dataset(session, load_data_dir(args.data_dir))
    print_report(report)
    print_counts()
    if report.errors:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
