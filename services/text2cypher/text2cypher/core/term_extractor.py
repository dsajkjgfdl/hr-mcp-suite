from __future__ import annotations

import json
import re
from typing import Any

from llama_index.core.prompts import PromptTemplate
from llama_index.llms.openai_like import OpenAILike
from pydantic import BaseModel, Field

from text2cypher.config import AppSettings

MENTION_TYPES = {"Organization", "Department", "Position", "Title"}


class ExtractedMention(BaseModel):
    text: str
    type: str
    span_start: int | None = None
    span_end: int | None = None
    search_hints: list[str] = Field(default_factory=list)


class ExtractedConstraint(BaseModel):
    source: str
    relation: str
    target: str


class TermExtractionResult(BaseModel):
    mentions: list[ExtractedMention] = Field(default_factory=list)
    constraints: list[ExtractedConstraint] = Field(default_factory=list)


class LLMTermExtractor:
    def __init__(
        self,
        settings: AppSettings,
        *,
        llm_cls: type = OpenAILike,
    ) -> None:
        self._settings = settings
        self._llm_cls = llm_cls

    def extract(self, question: str) -> TermExtractionResult:
        raw = self._predict(question)
        result = _parse_extraction_json(raw)
        return _sanitize_result(result, question)

    def _predict(self, question: str) -> str:
        llm = self._llm_cls(
            model=self._settings.llm.model,
            api_key=self._settings.llm.api_key,
            api_base=self._settings.llm.base_url,
            temperature=0.0,
            max_tokens=self._settings.llm.max_tokens,
            is_chat_model=True,
        )
        prompt = PromptTemplate(
            "可选字段 search_hints 用于存放用户原文的纠错或扩展召回词，不要输出数据库 canonical 值。\n"
            "每个 mention 可附带 search_hints 作为短字符串数组，例如 text=销售助力, type=Position, search_hints=[销售助理]。\n"
            "你是 HR 图谱问句的术语抽取器。只输出 JSON，不要输出解释。\n"
            "任务：从用户问题中抽取原文业务片段，不要输出 canonical 值、matched_value 或数据库不存在的值。\n"
            "允许 type 仅为 Organization、Department、Position、Title。\n"
            "如果“岗位”只是修饰词，mention text 应去掉“岗位”，例如“销售助理岗位”输出 text=“销售助理”。\n"
            "如果问题里存在公司和岗位/部门的从属关系，在 constraints 中输出 belongs_to_org。\n"
            "输出格式：{\"mentions\":[{\"text\":\"...\",\"type\":\"Position\",\"span_start\":0,\"span_end\":2}],"
            "\"constraints\":[{\"source\":\"...\",\"relation\":\"belongs_to_org\",\"target\":\"...\"}]}\n\n"
            "用户问题：{question}"
        )
        return str(llm.predict(prompt, question=question))


def _parse_extraction_json(raw_output: str) -> TermExtractionResult:
    text = raw_output.strip()
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.DOTALL)
    if fenced:
        text = fenced.group(1)
    else:
        start = text.find("{")
        end = text.rfind("}")
        if start >= 0 and end > start:
            text = text[start : end + 1]

    payload = json.loads(text)
    _reject_canonical_fields(payload)
    return TermExtractionResult.model_validate(payload)


def _reject_canonical_fields(value: Any) -> None:
    if isinstance(value, dict):
        forbidden = {"matched_value", "canonical", "canonical_value"}
        present = forbidden.intersection(value)
        if present:
            raise ValueError(f"LLM extractor output contains forbidden canonical fields: {sorted(present)}")
        for item in value.values():
            _reject_canonical_fields(item)
    elif isinstance(value, list):
        for item in value:
            _reject_canonical_fields(item)


def _sanitize_result(result: TermExtractionResult, question: str) -> TermExtractionResult:
    mentions: list[ExtractedMention] = []
    seen: set[tuple[str, str]] = set()
    for mention in result.mentions:
        text = mention.text.strip()
        if not text or mention.type not in MENTION_TYPES:
            continue
        span_start = mention.span_start
        span_end = mention.span_end
        if span_start is None or span_end is None or span_start < 0 or span_end <= span_start:
            start = question.find(text)
            span_start = start if start >= 0 else None
            span_end = start + len(text) if start >= 0 else None
        key = (text, mention.type)
        if key in seen:
            continue
        seen.add(key)
        mentions.append(
            ExtractedMention(
                text=text,
                type=mention.type,
                span_start=span_start,
                span_end=span_end,
                search_hints=_sanitize_search_hints(mention.search_hints),
            )
        )

    valid_sources = {mention.text for mention in mentions}
    constraints = [
        constraint
        for constraint in result.constraints
        if constraint.source in valid_sources and constraint.target in valid_sources
    ]
    return TermExtractionResult(
        mentions=mentions,
        constraints=constraints,
    )


def _sanitize_search_hints(search_hints: list[str]) -> list[str]:
    hints: list[str] = []
    seen: set[str] = set()
    for hint in search_hints:
        text = str(hint).strip()
        if not text or len(text) > 40:
            continue
        key = text.casefold()
        if key in seen:
            continue
        seen.add(key)
        hints.append(text)
        if len(hints) >= 5:
            break
    return hints
