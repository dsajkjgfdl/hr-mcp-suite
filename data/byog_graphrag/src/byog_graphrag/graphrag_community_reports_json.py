from __future__ import annotations

import json
import logging
import traceback
from typing import Any

from graphrag.index.operations.summarize_communities import (
    community_reports_extractor as extractor_module,
)
from graphrag_llm.completion.lite_llm_completion import LiteLLMCompletion

logger = logging.getLogger(__name__)

JSON_OUTPUT_INSTRUCTION = """

Return only one valid JSON object. Do not wrap the response in Markdown or code
fences. The JSON object must contain exactly these top-level fields:
"title" (string), "summary" (string), "rating" (number),
"rating_explanation" (string), and "findings" (array of objects with string
"summary" and "explanation" fields).
Every object in the findings array must include both "summary" and
"explanation"; never omit either field. Do not include literal control
characters inside string values. Escape newlines as \\n and double quotes as \\".
"""

_EXTRACTOR_PATCH_MARKER = "_byog_json_object_patch_applied"
_LITELLM_PATCH_MARKER = "_byog_dict_response_format_patch_applied"
_MAX_REPORT_ATTEMPTS = 2


def apply_community_report_json_patch() -> None:
    """Force GraphRAG community reports through JSON object mode and validation."""
    _patch_litellm_dict_response_format()
    extractor_cls = extractor_module.CommunityReportsExtractor
    if getattr(extractor_cls, _EXTRACTOR_PATCH_MARKER, False):
        return

    async def patched_call(self, input_text: str):
        output = None
        last_error: Exception | None = None
        last_traceback = ""
        prompt = self._extraction_prompt.format(**{
            extractor_module.INPUT_TEXT_KEY: input_text,
            extractor_module.MAX_LENGTH_KEY: str(self._max_report_length),
        })
        prompt = f"{prompt.rstrip()}{JSON_OUTPUT_INSTRUCTION}"

        for attempt in range(_MAX_REPORT_ATTEMPTS):
            request_prompt = prompt
            if last_error is not None:
                request_prompt = (
                    f"{prompt}\n\nThe previous response failed JSON validation: "
                    f"{last_error}. Return a corrected JSON object with the exact "
                    "schema requested above."
                )

            try:
                response = await self._model.completion_async(
                    messages=request_prompt,
                    response_format={"type": "json_object"},
                )
                raw_output = _response_content(response)
                parsed_output = _repair_report_json(json.loads(raw_output))
                output = extractor_module.CommunityReportResponse.model_validate(
                    parsed_output
                )
                break
            except Exception as e:
                last_error = e
                last_traceback = traceback.format_exc()
                if attempt < _MAX_REPORT_ATTEMPTS - 1:
                    logger.warning(
                        "community report JSON validation failed; retrying",
                        exc_info=True,
                    )
                    continue

                logger.exception("error generating community report")
                self._on_error(e, last_traceback, None)

        text_output = self._get_text_output(output) if output else ""
        return extractor_module.CommunityReportsResult(
            structured_output=output,
            output=text_output,
        )

    extractor_cls.__call__ = patched_call
    setattr(extractor_cls, _EXTRACTOR_PATCH_MARKER, True)


def _repair_report_json(parsed_output: Any) -> Any:
    """Repair small schema misses that are safe to infer locally."""
    if not isinstance(parsed_output, dict):
        return parsed_output

    findings = parsed_output.get("findings")
    if not isinstance(findings, list):
        return parsed_output

    for finding in findings:
        if not isinstance(finding, dict):
            continue
        explanation = finding.get("explanation")
        if isinstance(explanation, str) and explanation.strip():
            continue
        summary = finding.get("summary")
        if isinstance(summary, str) and summary.strip():
            finding["explanation"] = summary

    return parsed_output


def _patch_litellm_dict_response_format() -> None:
    """Let GraphRAG pass OpenAI-style response_format dicts without Pydantic parsing."""
    if getattr(LiteLLMCompletion, _LITELLM_PATCH_MARKER, False):
        return

    original_completion = LiteLLMCompletion.completion
    original_completion_async = LiteLLMCompletion.completion_async

    def patched_completion(self, /, **kwargs):
        response_format = kwargs.get("response_format")
        if not isinstance(response_format, dict):
            return original_completion(self, **kwargs)

        messages = kwargs.pop("messages")
        response_format = kwargs.pop("response_format")
        is_streaming = kwargs.get("stream") or False
        if is_streaming:
            msg = "response_format is not supported for streaming completions."
            raise ValueError(msg)

        request_metrics = kwargs.pop("metrics", None) or {}
        if not self._track_metrics:
            request_metrics = None

        if isinstance(messages, str):
            messages = [{"role": "user", "content": messages}]

        try:
            return self._completion(
                messages=messages,
                metrics=request_metrics,
                response_format=response_format,
                **kwargs,
            )
        finally:
            if request_metrics is not None:
                self._metrics_store.update_metrics(metrics=request_metrics)

    async def patched_completion_async(self, /, **kwargs):
        response_format = kwargs.get("response_format")
        if not isinstance(response_format, dict):
            return await original_completion_async(self, **kwargs)

        messages = kwargs.pop("messages")
        response_format = kwargs.pop("response_format")
        is_streaming = kwargs.get("stream") or False
        if is_streaming:
            msg = "response_format is not supported for streaming completions."
            raise ValueError(msg)

        request_metrics = kwargs.pop("metrics", None) or {}
        if not self._track_metrics:
            request_metrics = None

        if isinstance(messages, str):
            messages = [{"role": "user", "content": messages}]

        try:
            return await self._completion_async(
                messages=messages,
                metrics=request_metrics,
                response_format=response_format,
                **kwargs,
            )
        finally:
            if request_metrics is not None:
                self._metrics_store.update_metrics(metrics=request_metrics)

    LiteLLMCompletion.completion = patched_completion
    LiteLLMCompletion.completion_async = patched_completion_async
    setattr(LiteLLMCompletion, _LITELLM_PATCH_MARKER, True)


def _response_content(response: Any) -> str:
    content = getattr(response, "content", None)
    if isinstance(content, str):
        return content

    choices = getattr(response, "choices", None)
    if choices:
        message = getattr(choices[0], "message", None)
        message_content = getattr(message, "content", None)
        if isinstance(message_content, str):
            return message_content

    raise ValueError("Community report LLM response did not include text content.")
