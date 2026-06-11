from __future__ import annotations

import re

CODE_FENCE_PATTERN = re.compile(r"^```[a-zA-Z0-9_-]*\s*|\s*```$", re.MULTILINE)
PROHIBITED_CLAUSE_PATTERNS = (
    (re.compile(r"\bCREATE\b"), "CREATE"),
    (re.compile(r"\bMERGE\b"), "MERGE"),
    (re.compile(r"\bDELETE\b"), "DELETE"),
    (re.compile(r"\bDETACH\s+DELETE\b"), "DETACH DELETE"),
    (re.compile(r"\bSET\b"), "SET"),
    (re.compile(r"\bREMOVE\b"), "REMOVE"),
    (re.compile(r"\bDROP\b"), "DROP"),
    (re.compile(r"\bCALL\s+DBMS\b"), "CALL DBMS"),
    (re.compile(r"\bCREATE\s+INDEX\b"), "CREATE INDEX"),
    (re.compile(r"\bCREATE\s+CONSTRAINT\b"), "CREATE CONSTRAINT"),
    (re.compile(r"\bDROP\s+INDEX\b"), "DROP INDEX"),
    (re.compile(r"\bDROP\s+CONSTRAINT\b"), "DROP CONSTRAINT"),
)
FULLWIDTH_PUNCTUATION_REPLACEMENTS = {
    "，": ",",
    "；": ";",
    "：": ":",
    "（": "(",
    "）": ")",
}


def normalize_cypher(text: str | None) -> str:
    if not text:
        return ""
    stripped = text.strip()
    stripped = CODE_FENCE_PATTERN.sub("", stripped).strip()
    if stripped.lower().startswith("generated cypher query:"):
        stripped = stripped.split(":", 1)[1].strip()
    return stripped


def contains_prohibited_clause(cypher: str) -> str | None:
    upper = normalize_cypher(cypher).upper()
    for pattern, token in PROHIBITED_CLAUSE_PATTERNS:
        if pattern.search(upper):
            return token
    return None


def find_unquoted_fullwidth_punctuation(cypher: str) -> tuple[str, str, int] | None:
    in_single = False
    in_double = False
    in_backtick = False
    escaped = False

    for index, char in enumerate(cypher):
        if escaped:
            escaped = False
            continue
        if char == "\\" and (in_single or in_double):
            escaped = True
            continue
        if char == "'" and not in_double and not in_backtick:
            in_single = not in_single
            continue
        if char == '"' and not in_single and not in_backtick:
            in_double = not in_double
            continue
        if char == "`" and not in_single and not in_double:
            in_backtick = not in_backtick
            continue
        if not in_single and not in_double and not in_backtick and char in FULLWIDTH_PUNCTUATION_REPLACEMENTS:
            return char, FULLWIDTH_PUNCTUATION_REPLACEMENTS[char], index

    return None
