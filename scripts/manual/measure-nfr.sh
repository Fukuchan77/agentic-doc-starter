#!/usr/bin/env bash
set -euo pipefail

# Measure the non-functional requirements against the running local services.
# Exit codes: 0 = PASS, 1 = FAIL, 2 = usage error, 3 = NOT_RUN (missing prerequisites).
# Usage: bash scripts/manual/measure-nfr.sh [--preflight-done]
#   --preflight-done: the caller has just run preflight.sh. With MLX that check uses the
#   model and takes several GiB for a while, so a second check would report too little memory.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"

case "${1:-}" in
  --preflight-done) ;;
  "")
    if ! bash "${SCRIPT_DIR}/preflight.sh" nfr; then
      exit 3
    fi
    ;;
  *)
    echo "measure-nfr: unknown argument '$1'" >&2
    exit 2
    ;;
esac

exec uv run --directory "${ROOT}/services/api" python "${SCRIPT_DIR}/measure_nfr.py"
