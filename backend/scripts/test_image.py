"""Run the full screening pipeline on a real image with the live Gemini API and print a debug report.

Usage:
    python scripts/test_image.py --image test_images/label.jpg [--save-json reports/label.json]
                                 [--product-name NAME] [--brand BRAND]

Needs GEMINI_API_KEY in .env and an initialised, seeded database. The result is stored in screening
history like any API screening. The API key is never printed.
"""

import _bootstrap  # noqa: F401

import argparse
import asyncio
import sys
from pathlib import Path

from app.core.config import get_settings
from app.core.database import SessionLocal, engine, missing_tables
from app.core.errors import AppError
from app.core.logging import configure_logging
from app.services.debug_report import format_report, response_json
from app.services.gemini_service import GeminiService
from app.services.screening_service import ScreeningService


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--image", type=Path, required=True)
    parser.add_argument("--save-json", type=Path)
    parser.add_argument("--product-name")
    parser.add_argument("--brand")
    args = parser.parse_args()

    settings = get_settings()
    configure_logging("WARNING")
    if not args.image.is_file():
        print(f"Image not found: {args.image}")
        return 2
    if missing_tables(engine):
        print("Database is not initialised. Run: python scripts/init_db.py ; python scripts/seed_db.py")
        return 2
    if settings.gemini_api_key is None:
        print("GEMINI_API_KEY is not set. Copy .env.example to .env and add your key.")
        return 2

    print(f"Image: {args.image.name} ({args.image.stat().st_size / 1024:.0f} KB)   model: {settings.gemini_model}")
    with SessionLocal() as session:
        service = ScreeningService(session, settings, GeminiService(settings))
        try:
            outcome = asyncio.run(service.screen(args.image.read_bytes(), args.product_name, args.brand))
        except AppError as exc:
            print(f"Screening failed [{exc.code}] (HTTP {exc.status_code}): {exc.message}")
            return 1

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # Windows consoles default to a legacy code page
    print(format_report(outcome))
    if args.save_json:
        args.save_json.parent.mkdir(parents=True, exist_ok=True)
        args.save_json.write_text(response_json(outcome), encoding="utf-8")
        print(f"\nSaved JSON: {args.save_json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
