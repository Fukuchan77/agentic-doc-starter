#!/usr/bin/env bash
# forbid-model-ids.sh — hardcoded LLM model-ID detection gate.
#
# Model IDs live in packages/config/src/model-allowlist.ts (TS SSOT) and
# services/*/app/config*.py (Python SSOT). Hardcoded model ID literals in
# source or config files anywhere else under apps/**, packages/**, or
# services/** fail the gate.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"

while [ "$#" -gt 0 ]; do
  case "$1" in
    --root)
      if [ "$#" -lt 2 ] || [ -z "${2:-}" ]; then
        echo "ERROR [forbid-model-ids]: --root requires a directory argument." >&2
        exit 2
      fi
      ROOT="$2"
      shift 2
      ;;
    *)
      echo "ERROR [forbid-model-ids]: Unknown argument: $1" >&2
      echo "Usage: $0 [--root DIR]" >&2
      exit 2
      ;;
  esac
done

if [ ! -d "$ROOT" ]; then
  echo "ERROR [forbid-model-ids]: Root directory does not exist: $ROOT" >&2
  exit 2
fi

cd "$ROOT"

SCAN_DIRS=()
for dir in apps packages services; do
  if [ -d "$dir" ]; then
    SCAN_DIRS+=("$dir")
  fi
done

if [ "${#SCAN_DIRS[@]}" -eq 0 ]; then
  echo "OK [forbid-model-ids]: No hardcoded model IDs found."
  exit 0
fi

# Directory exclusions (passed to grep --exclude-dir).
# Every entry MUST have an immediately preceding "# Reason:" comment.
EXCLUDE_DIRS=(
  # Reason: third-party JS/TS dependencies managed by pnpm
  "node_modules"
  # Reason: Next.js build output directory
  ".next"
  # Reason: compiled build artifacts
  "dist"
  # Reason: Python virtual environments
  ".venv"
  # Reason: Python bytecode cache
  "__pycache__"
  # Reason: pytest cache directory
  ".pytest_cache"
  # Reason: ruff lint cache directory
  ".ruff_cache"
  # Reason: mypy cache directory
  ".mypy_cache"
)

# Path/file exclusions (extended regexes filtered from grep output).
# Every entry MUST have an immediately preceding "# Reason:" comment.
EXCLUDE_PATH_PATTERNS=(
  # Reason: TypeScript model allowlist SSOT
  '(^|/)packages/config/src/model-allowlist\.ts:'
  # Reason: Agent API Python model allowlist SSOT
  '(^|/)services/api/app/config/settings\.py:'
  # Reason: Document Service Python model allowlist SSOT
  '(^|/)services/doc/app/config\.py:'
  # Reason: generated OpenAPI/SSE contract snapshots and TypeScript types
  '(^|/)packages/schemas/src/generated/'
  # Reason: unit and integration test suites
  '(^|/)tests/'
  # Reason: TypeScript spec test files
  '\.spec\.(ts|tsx|mts):'
  # Reason: pnpm dependency lockfile
  '(^|/)pnpm-lock\.yaml:'
  # Reason: uv Python dependency lockfile
  '(^|/)uv\.lock:'
)

MODEL_FAMILIES='claude-[a-z0-9]|gpt-[0-9]|granite[0-9]|gemma[0-9]|llama-?[0-9]|gemini-[a-z0-9]|qwen[0-9]|deepseek|mistral-[a-z0-9]'
CODE_PATTERN='[:=][[:space:]]*["'\''`][a-zA-Z0-9_./:-]*('"$MODEL_FAMILIES"')'
DATA_PATTERN='[:=][[:space:]]*["'\'']?[a-zA-Z0-9_./:-]*('"$MODEL_FAMILIES"')'

exclude_dir_args=()
for dir in "${EXCLUDE_DIRS[@]}"; do
  exclude_dir_args+=("--exclude-dir=$dir")
done

exclude_path_args=()
for pattern in "${EXCLUDE_PATH_PATTERNS[@]}"; do
  exclude_path_args+=(-e "$pattern")
done

code_matches="$(
  grep -rEn \
    --include='*.ts' --include='*.tsx' --include='*.mts' --include='*.py' \
    "${exclude_dir_args[@]}" \
    -E "$CODE_PATTERN" \
    "${SCAN_DIRS[@]}" 2>/dev/null || true
)"

data_matches="$(
  grep -rEn \
    --include='*.json' --include='*.yaml' --include='*.yml' --include='*.toml' \
    "${exclude_dir_args[@]}" \
    -E "$DATA_PATTERN" \
    "${SCAN_DIRS[@]}" 2>/dev/null || true
)"

raw_matches=""
if [ -n "$code_matches" ] && [ -n "$data_matches" ]; then
  raw_matches="${code_matches}"$'\n'"${data_matches}"
elif [ -n "$code_matches" ]; then
  raw_matches="$code_matches"
elif [ -n "$data_matches" ]; then
  raw_matches="$data_matches"
fi

matches=""
if [ -n "$raw_matches" ]; then
  if [ "${#exclude_path_args[@]}" -gt 0 ]; then
    matches="$(printf '%s\n' "$raw_matches" | grep -vE "${exclude_path_args[@]}" || true)"
  else
    matches="$raw_matches"
  fi
fi

if [ -n "$matches" ]; then
  echo "ERROR [forbid-model-ids]: Hardcoded LLM model ID detected outside allowlist SSOT:"
  echo ""
  echo "$matches"
  echo ""
  echo "Move model IDs into packages/config/src/model-allowlist.ts or services/*/app/config*."
  exit 1
fi

echo "OK [forbid-model-ids]: No hardcoded model IDs found."
