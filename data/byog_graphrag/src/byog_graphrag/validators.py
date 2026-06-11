from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

import pandas as pd


@dataclass(frozen=True, slots=True)
class ValidationIssue:
    level: str
    message: str


@dataclass(frozen=True, slots=True)
class ValidationReport:
    ok: bool
    errors: list[ValidationIssue] = field(default_factory=list)
    warnings: list[ValidationIssue] = field(default_factory=list)
    entity_counts: dict[str, int] = field(default_factory=dict)
    relationship_count: int = 0


def _is_empty_collection(value: object) -> bool:
    if value is None:
        return True
    try:
        return len(value) == 0  # type: ignore[arg-type]
    except TypeError:
        return False


def validate_export_tables(entities_df: pd.DataFrame, relationships_df: pd.DataFrame) -> ValidationReport:
    errors: list[ValidationIssue] = []
    warnings: list[ValidationIssue] = []

    if entities_df.empty:
        errors.append(ValidationIssue(level="error", message="entity table is empty"))
    if relationships_df.empty:
        errors.append(ValidationIssue(level="error", message="relationship table is empty"))
    if not entities_df.empty and entities_df["title"].duplicated().any():
        errors.append(ValidationIssue(level="error", message="duplicate entity titles detected"))
    if not entities_df.empty and entities_df["id"].duplicated().any():
        errors.append(ValidationIssue(level="error", message="duplicate entity ids detected"))

    known_titles = set(entities_df["title"].tolist()) if not entities_df.empty else set()
    if not relationships_df.empty:
        missing = relationships_df[
            ~relationships_df["source"].isin(known_titles) | ~relationships_df["target"].isin(known_titles)
        ]
        if not missing.empty:
            errors.append(
                ValidationIssue(level="error", message="relationship endpoint references missing entity title")
            )

    empty_descriptions = int((entities_df["description"].fillna("") == "").sum()) if not entities_df.empty else 0
    if empty_descriptions:
        warnings.append(
            ValidationIssue(level="warning", message=f"{empty_descriptions} entities have empty descriptions")
        )

    entity_counts = entities_df["type"].value_counts().sort_index().to_dict() if not entities_df.empty else {}
    return ValidationReport(
        ok=not errors,
        errors=errors,
        warnings=warnings,
        entity_counts=entity_counts,
        relationship_count=len(relationships_df),
    )


def validate_phase_two_tables(
    entities_df: pd.DataFrame,
    relationships_df: pd.DataFrame,
    text_units_df: pd.DataFrame,
) -> ValidationReport:
    report = validate_export_tables(entities_df, relationships_df)
    errors = list(report.errors)
    warnings = list(report.warnings)

    if text_units_df.empty:
        errors.append(ValidationIssue(level="error", message="text unit table is empty"))

    known_text_unit_ids = set(text_units_df["id"].tolist()) if not text_units_df.empty else set()
    for source_name, frame in [("entity", entities_df), ("relationship", relationships_df)]:
        if "text_unit_ids" not in frame.columns:
            errors.append(
                ValidationIssue(level="error", message=f"{source_name} table is missing text_unit_ids")
            )
            continue
        exploded = frame[["id", "text_unit_ids"]].explode("text_unit_ids")
        exploded = exploded[exploded["text_unit_ids"].notna()]
        if not exploded.empty:
            missing = exploded[~exploded["text_unit_ids"].isin(known_text_unit_ids)]
            if not missing.empty:
                errors.append(
                    ValidationIssue(
                        level="error",
                        message=f"{source_name} table references missing text unit id",
                    )
                )

    if not text_units_df.empty:
        orphan_entities = text_units_df["entity_ids"].apply(_is_empty_collection).sum()
        orphan_relationships = text_units_df["relationship_ids"].apply(_is_empty_collection).sum()
        if int(orphan_entities):
            warnings.append(
                ValidationIssue(
                    level="warning",
                    message=f"{int(orphan_entities)} text units do not link to any entities",
                )
            )
        if int(orphan_relationships):
            warnings.append(
                ValidationIssue(
                    level="warning",
                    message=f"{int(orphan_relationships)} text units do not link to any relationships",
                )
            )

    return ValidationReport(
        ok=not errors,
        errors=errors,
        warnings=warnings,
        entity_counts=report.entity_counts,
        relationship_count=report.relationship_count,
    )


def write_validation_report(root: Path, report: ValidationReport) -> None:
    logs_dir = root / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    (logs_dir / "export-summary.json").write_text(
        json.dumps(asdict(report), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    lines = [
        "# Export Summary",
        f"- ok: {report.ok}",
        f"- relationships: {report.relationship_count}",
    ]
    lines.extend(f"- entity_type {key}: {value}" for key, value in report.entity_counts.items())
    lines.extend(f"- error: {issue.message}" for issue in report.errors)
    lines.extend(f"- warning: {issue.message}" for issue in report.warnings)
    (logs_dir / "export-summary.md").write_text("\n".join(lines), encoding="utf-8")
