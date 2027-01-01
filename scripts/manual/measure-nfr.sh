#!/usr/bin/env bash
set -euo pipefail

# Measure the non-functional requirements against the running local services.
# Exit codes: 0 = PASS, 1 = FAIL, 3 = NOT_RUN (missing prerequisites).
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"

if ! bash "${SCRIPT_DIR}/preflight.sh" nfr; then
  exit 3
fi

exec uv run --directory "${ROOT}/services/api" python "${SCRIPT_DIR}/measure_nfr.py"
