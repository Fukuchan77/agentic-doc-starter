"""Deterministic OpenAPI 3.1 and SSE JSON Schema exporter (SSOT)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import TYPE_CHECKING

from app.config.settings import Settings
from app.main import AppOverrides, create_app
from app.models.contracts import SSE_EVENT_ADAPTER

if TYPE_CHECKING:
    from collections.abc import Sequence

    from app.agents.document_analyzer import AnalysisOutcome
    from app.models.contracts import EvidenceBoundingBox


class _UnusedAnalyzer:
    async def assess(
        self,
        document_text: str,
        evidence: Sequence[EvidenceBoundingBox],
    ) -> AnalysisOutcome:
        raise NotImplementedError


def export_contracts(openapi_out: Path, sse_out: Path) -> None:
    """Write deterministic JSON snapshots for OpenAPI 3.1 and SSE event contracts."""
    fixed_settings = Settings(app_env="local", access_guard="dev_headers")
    # The schema never calls the model, and the environment's provider may have no credentials here.
    application = create_app(AppOverrides(settings=fixed_settings, analyzer=_UnusedAnalyzer()))
    openapi_out.parent.mkdir(parents=True, exist_ok=True)
    sse_out.parent.mkdir(parents=True, exist_ok=True)

    openapi_schema = application.openapi()
    openapi_out.write_text(
        json.dumps(openapi_schema, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    sse_schema = SSE_EVENT_ADAPTER.json_schema()
    sse_out.write_text(
        json.dumps(sse_schema, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def main() -> int:
    """CLI entrypoint for scripts/sync-contracts.sh."""
    parser = argparse.ArgumentParser(description="Export OpenAPI 3.1 and SSE JSON Schemas.")
    parser.add_argument("--openapi-out", type=Path, required=True)
    parser.add_argument("--sse-out", type=Path, required=True)
    args = parser.parse_args()
    export_contracts(args.openapi_out, args.sse_out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
