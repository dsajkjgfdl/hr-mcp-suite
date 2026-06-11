from __future__ import annotations

import re


_TECHNICAL_SCHEMA_PROPERTY = re.compile(r"\s+- `(?:run_id|record_json)`:")
_SCHEMA_SAMPLE_SUFFIX = re.compile(r"\s+(?:Example|Min):.*$")
_FENCED_CODE_BLOCK = re.compile(r"```.*?```", flags=re.DOTALL)


def compact_schema_text(schema_text: str) -> str:
    lines: list[str] = []
    for line in schema_text.splitlines():
        if _TECHNICAL_SCHEMA_PROPERTY.match(line):
            continue
        line = _SCHEMA_SAMPLE_SUFFIX.sub("", line).rstrip()
        if line:
            lines.append(line)
    return "\n".join(lines)


def compact_profile_text(profile_text: str) -> str:
    without_examples = _FENCED_CODE_BLOCK.sub("", profile_text)
    return "\n".join(line.rstrip() for line in without_examples.splitlines() if line.strip())
