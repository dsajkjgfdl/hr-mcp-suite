from __future__ import annotations

import sys
from collections.abc import Sequence

from byog_graphrag.graphrag_community_reports_json import (
    apply_community_report_json_patch,
)
from byog_graphrag.graphrag_embedding_progress import (
    apply_embedding_total_progress_patch,
)


def main(argv: Sequence[str] | None = None) -> None:
    """Run GraphRAG CLI after applying BYOG runtime patches."""
    apply_community_report_json_patch()
    apply_embedding_total_progress_patch()

    from graphrag.cli.main import app

    if argv is None:
        app(prog_name="graphrag")
        return

    original_argv = sys.argv
    sys.argv = ["graphrag", *argv]
    try:
        app(prog_name="graphrag")
    finally:
        sys.argv = original_argv


if __name__ == "__main__":
    main()
