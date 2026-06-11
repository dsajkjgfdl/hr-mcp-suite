from __future__ import annotations

import re

PLACEHOLDER_VALUES = {
    "",
    "null",
    "none",
    "nan",
    "未填写",
}

PUNCT_ONLY_RE = re.compile(r"^[-_./\\|,:;·]+$")
WHITESPACE_RE = re.compile(r"\s+")


def is_placeholder(value: object) -> bool:
    if value is None:
        return True

    text = str(value).strip()
    if not text:
        return True
    if text.lower() in PLACEHOLDER_VALUES:
        return True
    if text in PLACEHOLDER_VALUES:
        return True
    return bool(PUNCT_ONLY_RE.match(text))


def clean_text(value: object) -> str | None:
    if is_placeholder(value):
        return None
    text = WHITESPACE_RE.sub(" ", str(value).strip())
    return text or None
