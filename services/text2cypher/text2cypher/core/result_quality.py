from __future__ import annotations

import logging

from text2cypher.core.models import ExecutionResult

logger = logging.getLogger(__name__)


AGGREGATE_MEASURE_NAME_PARTS = (
    "count",
    "total",
    "sum",
    "avg",
    "average",
    "number",
    "quantity",
    "人数",
    "数量",
    "总数",
    "计数",
    "平均",
)
MISSING_DIMENSION_MARKERS = {
    "null",
    "none",
    "n/a",
    "na",
    "unknown",
    "未知",
    "空",
    "无",
    "-",
}
MISSING_DIMENSION_SUBSTRINGS = ("未填写", "未填", "未提供", "未录入", "not filled")


def find_missing_dimension_quality_issue(execution: ExecutionResult) -> str | None:
    records = execution.records
    if not records:
        return None

    columns = execution.columns or list(dict.fromkeys(key for record in records for key in record))
    if len(columns) < 2:
        return None

    measure_columns = [column for column in columns if _looks_like_aggregate_measure_column(column, records)]
    if not measure_columns:
        return None

    dimension_columns = [column for column in columns if column not in measure_columns]
    if not dimension_columns:
        return None

    for row_index, record in enumerate(records, start=1):
        for column in dimension_columns:
            if _is_missing_dimension_value(record.get(column)):
                issue = (
                    "Execution result looks like a ranking/grouping result but contains a missing dimension value "
                    f"in column `{column}` at row {row_index}. Regenerate the Cypher and filter this grouping "
                    "dimension before aggregation."
                )
                logger.warning("find_missing_dimension_quality_issue -> detected: column=%r, row=%d, value=%r",
                               column, row_index, record.get(column))
                return issue

    return None


def _looks_like_aggregate_measure_column(column: str, records: list[dict]) -> bool:
    column_name = str(column).lower()
    if not any(part in column_name for part in AGGREGATE_MEASURE_NAME_PARTS):
        return False

    return any(_is_number(record.get(column)) for record in records)


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_missing_dimension_value(value) -> bool:
    if value is None:
        return True
    if not isinstance(value, str):
        return False

    stripped = value.strip()
    if not stripped:
        return True

    lowered = stripped.lower()
    if lowered in MISSING_DIMENSION_MARKERS:
        return True
    return any(marker in lowered for marker in MISSING_DIMENSION_SUBSTRINGS)
