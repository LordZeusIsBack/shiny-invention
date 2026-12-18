"""Create or upgrade the SQLite schema by running Alembic migrations to head.

Usage:  python scripts/init_db.py
Safe to run repeatedly; existing data is kept.
"""

import _bootstrap  # noqa: F401

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect

from app.core.config import get_settings
from app.core.database import engine, missing_tables


def upgrade_to_head(db_url: str | None = None) -> None:
    config = Config(str(_bootstrap.ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(_bootstrap.ROOT / "alembic"))
    if db_url:
        config.attributes["db_url"] = db_url
    command.upgrade(config, "head")


def main() -> None:
    url = get_settings().resolved_database_url
    print(f"Database: {url.rsplit('/', 1)[-1]}")
    upgrade_to_head()
    missing = missing_tables(engine)
    if missing:
        raise SystemExit(f"Initialisation incomplete, missing tables: {sorted(missing)}")
    print("Tables:", ", ".join(sorted(inspect(engine).get_table_names())))
    print("Database initialised. Next: python scripts/seed_db.py")


if __name__ == "__main__":
    main()
