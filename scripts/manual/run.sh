#!/usr/bin/env bash
# Run a manual test target after preflight checks and record results to markdown.
# Usage: bash scripts/manual/run.sh <ollama|mlx|e2e|nfr>
# Exit codes: 0 = PASS, 1 = FAIL, 2 = usage error, 3 = NOT_RUN (missing prerequisites).
set -uo pipefail

usage() {
  echo "Usage: bash scripts/manual/run.sh <ollama|mlx|e2e|nfr>" >&2
  exit 2
}

if [ "$#" -ne 1 ]; then
  usage
fi

target="$1"
case "$target" in
  ollama|mlx|e2e|nfr) ;;
  *)
    echo "run: unknown target '${target}' (expected: ollama, mlx, e2e, nfr)" >&2
    usage
    ;;
esac

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
results_dir="${MANUAL_RESULTS_DIR:-${ROOT}/manual-results}"

utc_file_ts="$(date -u +"%Y%m%dT%H%M%SZ")"
utc_iso_ts="$(date -u +"%Y-%m-%dT%H:%M:%SZ")"
result_file="${results_dir}/${utc_file_ts}-${target}.md"

os_info="$(uname -s 2>/dev/null || echo unknown) $(uname -r 2>/dev/null || echo unknown) ($(uname -m 2>/dev/null || echo unknown))"
ram_profile="${LOCAL_RAM_PROFILE:-16gb}"

case "$target" in
  mlx)
    if [ -n "${MLX_MODEL_NAME:-}" ]; then
      model_info="${MLX_MODEL_NAME}"
    elif [[ "${LLM_PROFILE_FAST:-}" == mlx:* ]]; then
      model_info="${LLM_PROFILE_FAST#mlx:}"
    else
      model_info="unset"
    fi
    ;;
  *)
    if [ -n "${LLM_PROFILE_FAST:-}" ]; then
      model_info="${LLM_PROFILE_FAST}"
    elif [ -n "${OLLAMA_MODEL:-}" ]; then
      model_info="${OLLAMA_MODEL}"
    else
      model_info="unset"
    fi
    ;;
esac

preflight_output="$(bash "${SCRIPT_DIR}/preflight.sh" "$target" 2>&1)"
preflight_rc=$?

memory_line="$(printf '%s\n' "$preflight_output" | grep -E '^(OK|MISSING) free_memory' | head -n 1 || true)"
if [ -n "$memory_line" ]; then
  memory_info="${memory_line} (profile=${ram_profile})"
else
  memory_info="unknown (profile=${ram_profile})"
fi

mkdir -p "$results_dir"

write_header() {
  local overall_status="$1"
  cat > "$result_file" <<EOF
# Manual Test Result: ${target}

- Status: ${overall_status}
- Timestamp: ${utc_iso_ts}
- Model: ${model_info}
- OS: ${os_info}
- Memory: ${memory_info}

## Preflight Checks

EOF
  while IFS= read -r line; do
    [ -z "$line" ] && continue
    printf -- '- %s\n' "$line" >> "$result_file"
  done <<< "$preflight_output"
}

if [ "$preflight_rc" -ne 0 ]; then
  write_header "NOT_RUN"
  cat >> "$result_file" <<EOF

## Items

- ${target}: NOT_RUN (prerequisites missing; see Preflight Checks above)
EOF
  printf '%s\n' "$preflight_output"
  echo "Manual test '${target}' NOT_RUN. Result recorded at: ${result_file}"
  exit 3
fi

test_output=""
test_rc=0

case "$target" in
  ollama)
    test_output="$(MANUAL_LLM_BACKEND=ollama uv run --directory "${ROOT}/services/api" pytest manual_tests --no-cov 2>&1)"
    test_rc=$?
    ;;
  mlx)
    test_output="$(MANUAL_LLM_BACKEND=mlx uv run --directory "${ROOT}/services/api" pytest manual_tests --no-cov 2>&1)"
    test_rc=$?
    ;;
  e2e)
    test_output="$(pnpm --filter @starter/web run test:e2e 2>&1)"
    test_rc=$?
    ;;
  nfr)
    test_output="$(bash "${SCRIPT_DIR}/measure-nfr.sh" --preflight-done 2>&1)"
    test_rc=$?
    ;;
esac

if [ "$test_rc" -eq 0 ]; then
  write_header "PASS"
  cat >> "$result_file" <<EOF

## Items

- ${target}: PASS

## Output

\`\`\`text
${test_output}
\`\`\`
EOF
  echo "Manual test '${target}' PASS. Result recorded at: ${result_file}"
  exit 0
elif [ "$test_rc" -eq 3 ]; then
  write_header "NOT_RUN"
  cat >> "$result_file" <<EOF

## Items

- ${target}: NOT_RUN

## Output

\`\`\`text
${test_output}
\`\`\`
EOF
  echo "Manual test '${target}' NOT_RUN. Result recorded at: ${result_file}"
  exit 3
else
  write_header "FAIL"
  cat >> "$result_file" <<EOF

## Items

- ${target}: FAIL (exit code ${test_rc})

## Failure Output

\`\`\`text
${test_output}
\`\`\`
EOF
  printf '%s\n' "$test_output" >&2
  echo "Manual test '${target}' FAIL. Result recorded at: ${result_file}" >&2
  exit 1
fi
