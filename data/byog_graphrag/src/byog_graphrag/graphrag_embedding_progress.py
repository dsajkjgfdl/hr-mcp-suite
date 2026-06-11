from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)

_PATCH_MARKER = "_byog_total_progress_patch_applied"
_INNER_PROGRESS_PREFIX = "generate embeddings progress"


def apply_embedding_total_progress_patch() -> None:
    """Patch GraphRAG embedding to log cumulative row progress per field."""
    from graphrag.index.operations.embed_text import embed_text as embed_text_module
    from graphrag.index.workflows import generate_text_embeddings as workflow_module

    if getattr(embed_text_module, _PATCH_MARKER, False):
        return

    async def patched_embed_text(
        input_table,
        callbacks,
        model,
        tokenizer,
        embed_column: str,
        batch_size: int,
        batch_max_tokens: int,
        num_threads: int,
        vector_store,
        id_column: str = "id",
        output_table=None,
    ) -> int:
        vector_store.create_index()

        buffer: list[dict[str, Any]] = []
        processed_rows = 0
        flush_size = batch_size * 4
        total_rows = await _table_length(input_table)
        field_name = _field_name(vector_store)
        progress_callbacks = _EmbeddingProgressCallbacks(callbacks)

        async def flush_buffer() -> None:
            nonlocal processed_rows

            batch_rows = len(buffer)
            processed_rows += await embed_text_module._flush_embedding_buffer(
                buffer,
                embed_column,
                id_column,
                progress_callbacks,
                model,
                tokenizer,
                batch_size,
                batch_max_tokens,
                num_threads,
                vector_store,
                output_table,
            )
            _log_total_progress(field_name, processed_rows, total_rows, batch_rows)
            buffer.clear()

        async for row in input_table:
            text = row.get(embed_column)
            if text is None:
                text = ""

            buffer.append({
                id_column: row[id_column],
                embed_column: text,
            })

            if len(buffer) >= flush_size:
                await flush_buffer()

        if buffer:
            await flush_buffer()

        return processed_rows

    embed_text_module.embed_text = patched_embed_text
    workflow_module.embed_text = patched_embed_text
    setattr(embed_text_module, _PATCH_MARKER, True)


class _EmbeddingProgressCallbacks:
    def __init__(self, callbacks) -> None:
        self._callbacks = callbacks

    def progress(self, progress) -> None:
        description = getattr(progress, "description", "")
        if isinstance(description, str) and description.startswith(
            _INNER_PROGRESS_PREFIX
        ):
            return
        self._callbacks.progress(progress)

    def __getattr__(self, name: str):
        return getattr(self._callbacks, name)


async def _table_length(input_table) -> int:
    try:
        return await input_table.length()
    except Exception:
        logger.exception("Unable to determine embedding table length.")
        return 0


def _field_name(vector_store) -> str:
    return str(getattr(vector_store, "index_name", "unknown"))


def _log_total_progress(
    field_name: str,
    processed_rows: int,
    total_rows: int,
    batch_rows: int,
) -> None:
    if total_rows > 0:
        percent = processed_rows / total_rows * 100
        logger.info(
            "Embedding field=%s rows=%d/%d percent=%.2f%% batch_rows=%d",
            field_name,
            processed_rows,
            total_rows,
            percent,
            batch_rows,
        )
        return

    logger.info(
        "Embedding field=%s rows=%d batch_rows=%d",
        field_name,
        processed_rows,
        batch_rows,
    )
