from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

FALSE_ENV_VALUES = {"0", "false", "no", "off"}
TRUE_ENV_VALUES = {"1", "true", "yes", "on"}
CHINA_TZ = timezone(timedelta(hours=8), "Asia/Shanghai")

_logger = logging.getLogger(__name__)


def project_root() -> Path:
    return Path(__file__).resolve().parents[3]


def china_now() -> datetime:
    return datetime.now(CHINA_TZ)


def default_trace_path() -> Path:
    return project_root() / "logs" / china_now().strftime("%Y-%m-%d") / "text2cypher_trace.md"


def is_enabled() -> bool:
    raw = os.getenv("TEXT2CYPHER_TRACE_ENABLED")
    if raw is None:
        return False
    normalized = raw.strip().lower()
    if normalized in FALSE_ENV_VALUES:
        return False
    return normalized in TRUE_ENV_VALUES


def resolve_trace_path() -> Path:
    raw = os.getenv("TEXT2CYPHER_TRACE_PATH")
    if not raw:
        return default_trace_path()

    path = Path(raw).expanduser()
    if not path.is_absolute():
        return project_root() / path
    return path


def record_limit() -> int:
    raw = os.getenv("TEXT2CYPHER_TRACE_RECORD_LIMIT")
    if not raw:
        return 5
    try:
        return max(0, int(raw))
    except ValueError:
        return 5


def write_human_trace(event: dict[str, Any]) -> None:
    if not is_enabled():
        return

    try:
        trace_path = resolve_trace_path()
        trace_path.parent.mkdir(parents=True, exist_ok=True)
        with trace_path.open("a", encoding="utf-8") as trace_file:
            trace_file.write(render_event(event, max_records=record_limit()))
    except Exception:
        _logger.warning("Failed to write text2cypher human trace", exc_info=True)


def render_event(event: dict[str, Any], *, max_records: int = 5) -> str:
    lines: list[str] = []
    lines.append(f"## MCP Call {event.get('call_id', '')}")
    lines.append("")
    lines.append(f"- timestamp: {_fmt(event.get('timestamp'))}")
    lines.append(f"- tool: {_fmt(event.get('tool'))}")
    lines.append(f"- status: {_fmt(event.get('status'))}")
    lines.append(f"- duration_ms: {_fmt(event.get('duration_ms'))}")

    input_payload = _as_dict(event.get("input"))
    if input_payload:
        lines.extend(["", "### Input"])
        _append_input(lines, input_payload)

    if event.get("status") == "error":
        lines.extend(["", "### Error"])
        error = _as_dict(event.get("error"))
        lines.append(f"- type: {_fmt(error.get('type'))}")
        lines.append(f"- message: {_fmt(error.get('message'))}")
        _append_input_cypher(lines, input_payload)
        lines.append("")
        return "\n".join(lines) + "\n"

    output_payload = _as_dict(event.get("output"))
    if output_payload:
        _append_generation(lines, output_payload)
        _append_validation(lines, output_payload)
        _append_execution(lines, output_payload, max_records=max_records)
        _append_term_resolution(lines, output_payload)
        _append_low_level_output(lines, input_payload, output_payload, max_records=max_records)

    lines.append("")
    return "\n".join(lines) + "\n"


def _append_input(lines: list[str], payload: dict[str, Any]) -> None:
    for key in ("question", "max_rows", "max_candidates", "auto_repair"):
        if key in payload:
            lines.append(f"- {key}: {_fmt(payload.get(key))}")
    evidence = payload.get("evidence")
    if evidence:
        lines.append(f"- evidence_preview: {_preview(str(evidence))}")
    _append_input_cypher(lines, payload)


def _append_input_cypher(lines: list[str], payload: dict[str, Any]) -> None:
    cypher = payload.get("cypher")
    if isinstance(cypher, str) and cypher:
        _append_code_block(lines, "Input Cypher", cypher)


def _append_generation(lines: list[str], payload: dict[str, Any]) -> None:
    generation = _as_dict(payload.get("generation"))
    if generation:
        cypher = generation.get("generated_cypher")
    else:
        cypher = payload.get("generated_cypher")
    if isinstance(cypher, str) and cypher:
        _append_code_block(lines, "Generated Cypher", cypher)


def _append_validation(lines: list[str], payload: dict[str, Any]) -> None:
    validation = _as_dict(payload.get("validation")) or payload
    if "valid" not in validation and "normalized_cypher" not in validation:
        return

    lines.extend(["", "### Validation"])
    if "valid" in validation:
        lines.append(f"- valid: {_fmt(validation.get('valid'))}")
    if validation.get("error"):
        lines.append(f"- error: {_fmt(validation.get('error'))}")
    diagnostics = validation.get("diagnostics")
    if diagnostics:
        lines.append(f"- diagnostics: {_fmt(diagnostics)}")

    cypher = validation.get("normalized_cypher")
    if isinstance(cypher, str) and cypher:
        _append_code_block(lines, "Normalized Cypher", cypher)


def _append_execution(lines: list[str], payload: dict[str, Any], *, max_records: int) -> None:
    execution = _as_dict(payload.get("execution")) or (
        payload if "records" in payload or "columns" in payload else {}
    )
    if not execution:
        return

    lines.extend(["", "### Execution"])
    columns = execution.get("columns") or []
    records = execution.get("records") or []
    lines.append(f"- columns: {_fmt(columns)}")
    lines.append(f"- row_count: {len(records)}")
    lines.append(f"- truncated: {_fmt(execution.get('truncated'))}")
    if execution.get("quality_issue"):
        lines.append(f"- quality_issue: {_fmt(execution.get('quality_issue'))}")

    cypher = execution.get("normalized_cypher")
    if isinstance(cypher, str) and cypher:
        _append_code_block(lines, "Execution Cypher", cypher)

    if isinstance(columns, list) and isinstance(records, list) and columns and max_records > 0:
        _append_records_table(lines, columns, records[:max_records])


def _append_term_resolution(lines: list[str], payload: dict[str, Any]) -> None:
    term_resolution = _as_dict(payload.get("term_resolution"))
    if not term_resolution and "mappings" in payload and "normalized_question" in payload:
        term_resolution = payload
    if not term_resolution:
        return

    lines.extend(["", "### Term Resolution"])
    for key in ("question", "normalized_question", "needs_clarification", "clarification_question"):
        if key in term_resolution and term_resolution.get(key) is not None:
            lines.append(f"- {key}: {_fmt(term_resolution.get(key))}")

    mappings = term_resolution.get("mappings") or []
    if not isinstance(mappings, list) or not mappings:
        return

    headers = ["source", "status", "field", "matched_value", "confidence", "top_candidates"]
    rows: list[list[Any]] = []
    for mapping in mappings:
        mapping_dict = _as_dict(mapping)
        label = _fmt(mapping_dict.get("label"))
        prop = _fmt(mapping_dict.get("property"))
        field = f"{label}.{prop}" if label or prop else ""
        rows.append(
            [
                mapping_dict.get("source"),
                mapping_dict.get("status"),
                field,
                mapping_dict.get("matched_value"),
                mapping_dict.get("confidence"),
                _format_candidates(mapping_dict.get("candidates")),
            ]
        )
    _append_table(lines, headers, rows)


def _append_low_level_output(
    lines: list[str],
    input_payload: dict[str, Any],
    output_payload: dict[str, Any],
    *,
    max_records: int,
) -> None:
    if "generation" in output_payload or "validation" in output_payload or "execution" in output_payload:
        return
    if "generated_cypher" in output_payload or "normalized_cypher" in output_payload:
        return
    if "records" in output_payload or "mappings" in output_payload:
        return
    if "cypher" in input_payload:
        return

    if output_payload:
        lines.extend(["", "### Output Summary"])
        for key, value in output_payload.items():
            if key in {"schema_text", "raw_output"}:
                continue
            if isinstance(value, (dict, list)):
                continue
            lines.append(f"- {key}: {_fmt(value)}")


def _append_records_table(lines: list[str], columns: list[Any], records: list[Any]) -> None:
    if not records:
        return
    lines.extend(["", "#### Records Preview"])
    headers = [str(column) for column in columns]
    rows = []
    for record in records:
        record_dict = _as_dict(record)
        rows.append([record_dict.get(column) for column in headers])
    _append_table(lines, headers, rows)


def _append_code_block(lines: list[str], title: str, code: str) -> None:
    lines.extend(["", f"### {title}", "```cypher", code, "```"])


def _append_table(lines: list[str], headers: list[str], rows: list[list[Any]]) -> None:
    lines.append("")
    lines.append("| " + " | ".join(_escape_cell(header) for header in headers) + " |")
    lines.append("| " + " | ".join("---" for _ in headers) + " |")
    for row in rows:
        lines.append("| " + " | ".join(_escape_cell(_fmt(value)) for value in row) + " |")


def _format_candidates(value: Any) -> str:
    if not isinstance(value, list):
        return ""
    formatted: list[str] = []
    for candidate in value[:5]:
        item = _as_dict(candidate)
        candidate_value = _fmt(item.get("value"))
        if not candidate_value:
            continue
        formatted.append(f"{candidate_value}({_fmt(item.get('score'))}, {_fmt(item.get('match_type'))})")
    return "; ".join(formatted)


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _fmt(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, (int, float, bool)):
        return str(value)
    return str(value)


def _preview(value: str, limit: int = 300) -> str:
    text = " ".join(value.split())
    if len(text) <= limit:
        return text
    return text[: limit - 3] + "..."


def _escape_cell(value: str) -> str:
    return value.replace("\\", "\\\\").replace("|", "\\|").replace("\n", "<br>")
