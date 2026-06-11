from __future__ import annotations

import logging

from llama_index.graph_stores.neo4j import Neo4jPropertyGraphStore
from llama_index.llms.openai_like import OpenAILike

from text2cypher.config import AppSettings
from text2cypher.core.cypher import normalize_cypher
from text2cypher.core.models import GenerationResult

logger = logging.getLogger(__name__)


CYPHER_GENERATION_GUIDANCE = (
    "Cypher generation requirements:\n"
    "- Use read-only Cypher only.\n"
    "- Use ASCII punctuation in Cypher syntax. Do not use Chinese/full-width punctuation outside string literals.\n"
    "- For employee/person name filters such as `employee_name`, preserve the exact user-provided name literal. "
    "Do not insert, remove, or normalize spaces. For example, `老王1366` must not become `老王 1366`.\n"
)


class CypherGenerator:
    def __init__(self, settings: AppSettings, llm_cls: type = OpenAILike) -> None:
        self._settings = settings
        self._llm_cls = llm_cls

    def _build_llm(self):
        return self._llm_cls(
            model=self._settings.llm.model,
            api_key=self._settings.llm.api_key,
            api_base=self._settings.llm.base_url,
            temperature=self._settings.llm.temperature,
            max_tokens=self._settings.llm.max_tokens,
            is_chat_model=True,
        )

    def _compose_profile_section(self) -> str:
        profile = self._settings.profile
        if not profile.content.strip():
            return ""

        source = f"\nSource: {profile.path}" if profile.path else ""
        return f"Text2Cypher business profile:{source}\n{profile.content.strip()}"

    def _compose_question(self, question: str, evidence: str) -> str:
        question_parts = [question.strip(), CYPHER_GENERATION_GUIDANCE]
        profile_section = self._compose_profile_section()
        if profile_section:
            question_parts.append(profile_section)
        if not evidence.strip():
            return "\n\n".join(question_parts)
        question_parts.append(f"Additional evidence:\n{evidence.strip()}")
        return "\n\n".join(question_parts)

    def generate(self, *, question: str, schema_text: str, evidence: str = "") -> GenerationResult:
        logger.info("generate: question=%r, evidence=%r, schema_text length=%d",
                     question, evidence, len(schema_text))
        llm = self._build_llm()
        prompt = Neo4jPropertyGraphStore.text_to_cypher_template
        effective_question = self._compose_question(question, evidence)
        logger.debug("generate: effective_question length=%d", len(effective_question))
        raw_output = llm.predict(prompt, schema=schema_text, question=effective_question)
        normalized = normalize_cypher(raw_output)
        logger.info("generate -> raw_output length=%d, normalized_cypher=%r", len(raw_output), normalized)
        return GenerationResult(
            question=question,
            evidence=evidence,
            schema_text=schema_text,
            generated_cypher=normalized,
            raw_output=raw_output,
            profile_path=self._settings.profile.path,
            profile_digest=self._settings.profile.digest,
        )
