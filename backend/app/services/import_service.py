"""Idempotent import of curated ingredient data. Never touches screening history."""

import json
import logging
from pathlib import Path
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Ingredient, IngredientAlias, IngredientAssessment
from app.schemas.dataset import (
    AliasRecord,
    AssessmentRecord,
    DatasetPayload,
    ImportReport,
    IngredientRecord,
    TableReport,
)
from app.services.normalization_service import normalize_ingredient_name

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)


def load_data_dir(data_dir: Path) -> DatasetPayload:
    """Read data/ingredients.json, aliases.json and assessments.json (each `{"<key>": [...]}`)."""
    payload: dict[str, list[dict[str, Any]]] = {}
    for key in ("ingredients", "aliases", "assessments"):
        path = data_dir / f"{key}.json"
        payload[key] = json.loads(path.read_text(encoding="utf-8"))[key] if path.exists() else []
    return DatasetPayload(**payload)


def _apply(obj: object, values: dict[str, Any]) -> bool:
    """Set attributes that differ; return True if anything changed."""
    changed = False
    for field, value in values.items():
        if getattr(obj, field) != value:
            setattr(obj, field, value)
            changed = True
    return changed


def _validate(model: type[T], raw: dict[str, Any], label: str, report: ImportReport,
              table: TableReport) -> T | None:
    try:
        return model.model_validate(raw)
    except ValidationError as exc:
        table.invalid += 1
        first = exc.errors()[0]
        report.errors.append(f"{label} {raw.get('inci_name') or raw.get('alias')!r}: "
                             f"{'.'.join(map(str, first['loc']))}: {first['msg']}")
        return None


def import_dataset(session: Session, payload: DatasetPayload) -> ImportReport:
    """Upsert ingredients, then aliases, then assessments in one transaction."""
    report = ImportReport()
    by_norm: dict[str, Ingredient] = {
        i.normalized_name: i for i in session.scalars(select(Ingredient))
    }
    touched: set[int] = set()

    try:
        for raw in payload.ingredients:
            rec = _validate(IngredientRecord, raw, "ingredient", report, report.ingredients)
            if rec is None:
                continue
            norm = normalize_ingredient_name(rec.inci_name)
            values = rec.model_dump(mode="json")
            existing = by_norm.get(norm)
            if existing is None:
                ingredient = Ingredient(normalized_name=norm, **values)
                session.add(ingredient)
                by_norm[norm] = ingredient
                report.ingredients.inserted += 1
            elif _apply(existing, values):
                report.ingredients.updated += 1
            else:
                report.ingredients.skipped += 1
        session.flush()

        aliases = {a.normalized_alias: a for a in session.scalars(select(IngredientAlias))}
        for raw in payload.aliases:
            rec = _validate(AliasRecord, raw, "alias", report, report.aliases)
            if rec is None:
                continue
            target = by_norm.get(normalize_ingredient_name(rec.inci_name))
            norm_alias = normalize_ingredient_name(rec.alias)
            if target is None:
                report.aliases.invalid += 1
                report.errors.append(f"alias {rec.alias!r}: unknown ingredient {rec.inci_name!r}")
                continue
            if norm_alias in by_norm:
                # An alias equal to a canonical name would make exact matching ambiguous.
                clash = by_norm[norm_alias]
                if clash.id == target.id:
                    report.aliases.skipped += 1
                else:
                    report.aliases.invalid += 1
                    report.errors.append(f"alias {rec.alias!r}: is the canonical name of {clash.inci_name!r}")
                continue
            existing_alias = aliases.get(norm_alias)
            if existing_alias is None:
                alias = IngredientAlias(ingredient_id=target.id, alias=rec.alias,
                                        normalized_alias=norm_alias, source=rec.source)
                session.add(alias)
                aliases[norm_alias] = alias
                report.aliases.inserted += 1
            elif existing_alias.ingredient_id != target.id:
                report.aliases.invalid += 1
                report.errors.append(f"alias {rec.alias!r}: already points to another ingredient")
            elif _apply(existing_alias, {"alias": rec.alias, "source": rec.source}):
                report.aliases.updated += 1
            else:
                report.aliases.skipped += 1

        assessments = {
            (a.ingredient_id, a.assessment_type, a.jurisdiction, a.source_name): a
            for a in session.scalars(select(IngredientAssessment))
        }
        for raw in payload.assessments:
            rec = _validate(AssessmentRecord, raw, "assessment", report, report.assessments)
            if rec is None:
                continue
            target = by_norm.get(normalize_ingredient_name(rec.inci_name))
            if target is None:
                report.assessments.invalid += 1
                report.errors.append(f"assessment for {rec.inci_name!r}: unknown ingredient")
                continue
            values = rec.model_dump(exclude={"inci_name"})
            values["source_url"] = str(rec.source_url) if rec.source_url else None
            key = (target.id, rec.assessment_type, rec.jurisdiction, rec.source_name)
            existing_assessment = assessments.get(key)
            if existing_assessment is None:
                assessment = IngredientAssessment(ingredient_id=target.id, **values)
                session.add(assessment)
                assessments[key] = assessment
                report.assessments.inserted += 1
            elif _apply(existing_assessment, values):
                report.assessments.updated += 1
            else:
                report.assessments.skipped += 1
            touched.add(target.id)
        session.flush()

        # An ingredient with at least one source-backed assessment is "known"; manual needs_review is kept.
        for ingredient in by_norm.values():
            if ingredient.id in touched and ingredient.assessment_status == "insufficient_evidence":
                ingredient.assessment_status = "known"
        session.commit()
    except Exception:
        session.rollback()
        raise

    logger.info("dataset import finished report=%s", report.model_dump_json(exclude={"errors"}))
    return report
