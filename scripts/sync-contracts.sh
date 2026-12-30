#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
GEN_DIR="${ROOT_DIR}/packages/schemas/src/generated"
mkdir -p "${GEN_DIR}"

echo "[1/3] Exporting OpenAPI 3.1 & SSE event schemas from services/api (SSOT)..."
uv run --directory "${ROOT_DIR}/services/api" python -m app.export_contracts \
  --openapi-out "${GEN_DIR}/api-service.openapi.snapshot.json" \
  --sse-out "${GEN_DIR}/api-service.sse-events.schema.json"

echo "[2/3] Generating TypeScript contracts via isolated TS 6.0.3 (openapi-typescript)..."
pnpm --filter @starter/schemas run openapi:gen

echo "[3/3] Formatting generated artifacts & verifying drift tests..."
pnpm exec biome format --write "${GEN_DIR}/api-service.openapi.snapshot.json" "${GEN_DIR}/api-service.sse-events.schema.json"
pnpm --filter @starter/schemas run test

echo "Done: OpenAPI & SSE contracts are synchronized."
