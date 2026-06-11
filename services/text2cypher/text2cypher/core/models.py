from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class SchemaResult(BaseModel):
    schema_text: str
    structured_schema: dict[str, Any] = Field(default_factory=dict)
    node_labels: list[str] = Field(default_factory=list)
    relationship_types: list[str] = Field(default_factory=list)
    refreshed: bool = False


class GenerationResult(BaseModel):
    question: str
    evidence: str = ""
    schema_text: str
    generated_cypher: str
    raw_output: str
    profile_path: str | None = None
    profile_digest: str | None = None


class ValidationResult(BaseModel):
    valid: bool
    normalized_cypher: str
    error: str | None = None
    diagnostics: dict[str, Any] = Field(default_factory=dict)


class ExecutionResult(BaseModel):
    normalized_cypher: str
    columns: list[str] = Field(default_factory=list)
    records: list[dict[str, Any]] = Field(default_factory=list)
    truncated: bool = False
    quality_issue: str | None = None


class TermCandidate(BaseModel):
    label: str
    property: str
    value: str
    score: float
    match_type: str


class TermMapping(BaseModel):
    source: str
    label: str
    property: str
    matched_value: str | None = None
    confidence: float = 0.0
    candidates: list[TermCandidate] = Field(default_factory=list)
    status: str


class TermResolutionResult(BaseModel):
    question: str
    normalized_question: str
    mappings: list[TermMapping] = Field(default_factory=list)
    unresolved_terms: list[str] = Field(default_factory=list)
    needs_clarification: bool = False
    clarification_question: str | None = None


class QueryPlan(BaseModel):
    decision: Literal["query", "clarify"] = "query"
    result_type: Literal["records", "recommendation"]
    risk_level: Literal["low", "medium", "high"] = "low"
    scope: str = "全集团当前员工"
    assumptions: list[str] = Field(default_factory=list)
    selected_values: dict[str, list[str]] = Field(default_factory=dict)
    cypher: str = ""
    clarification_question: str | None = None
    raw_output: str = ""


class AnswerQuestionResult(BaseModel):
    generation: GenerationResult
    validation: ValidationResult
    execution: ExecutionResult | None = None
    result_type: Literal["records", "recommendation"] = "records"
    status: str = "success"
    answerable: bool = True
    should_retry: bool = False
    limitation: str | None = None
    repaired: bool = False
    quality_repaired: bool = False
    quality_issue: str | None = None
    term_resolution: TermResolutionResult | None = None
    term_resolution_error: str | None = None
    scope: str | None = None
    risk_level: str | None = None
    assumptions: list[str] = Field(default_factory=list)
    selected_values: dict[str, list[str]] = Field(default_factory=dict)
    timing: dict[str, float] = Field(default_factory=dict)
