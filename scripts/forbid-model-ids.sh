#!/usr/bin/env bash
# forbid-model-ids.sh — hardcoded LLM model-ID detection gate.
#
# Model IDs live in packages/config/src/model-allowlist.ts (TS SSOT) and
# services/*/app/config*.py (Python SSOT). Hardcoded model ID literals in
# source, script, or config files anywhere else under apps/**, packages/**,
# services/**, or scripts/** fail the gate.
#
# A model ID is recognised by name: the families on the allowlists and the
# prohibited-origin tokens (kept in step with check-origin-policy.py). An ID
# from any other family is not detected. Lines that hold only a comment are
# ignored.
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
for dir in apps packages services scripts; do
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
  '\.spec\.(ts|tsx|mts|cts|js|jsx|mjs|cjs):'
  # Reason: pnpm dependency lockfile
  '(^|/)pnpm-lock\.yaml:'
  # Reason: uv Python dependency lockfile
  '(^|/)uv\.lock:'
  # Reason: model-ID policy gate itself defines the detection regex
  '(^|/)scripts/forbid-model-ids\.sh:'
  # Reason: origin policy gate itself defines prohibited model token patterns
  '(^|/)scripts/check-origin-policy\.py:'
)

MODEL_FAMILIES='claude-[a-z0-9]|gpt-[0-9]|granite([0-9]|-[0-9]|-embedding)|gemma[0-9]|embeddinggemma|ruri-v[0-9]|text-embedding-[0-9]|embed-v[0-9]|llama-?[0-9]|gemini-[a-z0-9]|qwen[0-9]|deepseek|mistral-[a-z0-9]'
CODE_PATTERN='["'\''`][a-zA-Z0-9_./:${}-]*('"$MODEL_FAMILIES"')'
DATA_PATTERN='(([:=,\[]|^[[:space:]]*-)[[:space:]]*["'\'']?|["'\''])[a-zA-Z0-9_./:${}-]*('"$MODEL_FAMILIES"')'

# Matched case-insensitively, at the start of a string or after a separator, so
# vendor-prefixed IDs are caught and words that merely contain a token are not.
PROHIBITED_TOKENS='qwen|deepseek|chatglm|glm-|bge-|baai/|kimi|moonshot|minimax|yi-|internlm|baichuan|yandex|gigachat|kandinsky'
PROHIBITED_PREFIX='([a-zA-Z0-9_./:${}-]*[/:_.{-])?'
PROHIBITED_CODE_PATTERN='["'\''`]'"$PROHIBITED_PREFIX"'('"$PROHIBITED_TOKENS"')'
PROHIBITED_DATA_PATTERN='(([:=,\[]|^[[:space:]]*-)[[:space:]]*["'\'']?|["'\''])'"$PROHIBITED_PREFIX"'('"$PROHIBITED_TOKENS"')'

# Comment-only lines, per file type ("path:line:content"). A block comment that is
# closed and followed by code on the same line is not comment-only.
SLASH_COMMENT='^[^:]+\.(ts|tsx|mts|cts|js|jsx|mjs|cjs):[0-9]+:[[:space:]]*//'
BLOCK_OPEN='^[^:]+\.(ts|tsx|mts|cts|js|jsx|mjs|cjs):[0-9]+:[[:space:]]*/\*'
BLOCK_BODY='^[^:]+\.(ts|tsx|mts|cts|js|jsx|mjs|cjs):[0-9]+:[[:space:]]*\*([[:space:]/]|$)'
CODE_AFTER_BLOCK='\*/[[:space:]]*[^[:space:]]'
HASH_COMMENT='^[^:]+\.(py|sh|yaml|yml|toml):[0-9]+:[[:space:]]*#'

# A line starting with "*" is a comment only inside a block comment; elsewhere it
# is code (a generator method, a wrapped multiplication). Only a block opened at
# the start of a line counts, so "/*" inside a string cannot hide anything.
# Patterns go through the environment because `awk -v` rewrites backslashes.
drop_comment_lines() {
  SLASH="$SLASH_COMMENT" OPEN="$BLOCK_OPEN" BODY="$BLOCK_BODY" AFTER="$CODE_AFTER_BLOCK" \
    HASH="$HASH_COMMENT" awk '
    function in_block(file, target,    line, number, open) {
      while ((getline line < file) > 0) {
        if (++number >= target) break
        if (open) {
          if (index(line, "*/")) open = 0
        } else if (line ~ /^[[:space:]]*\/\*/) {
          sub(/^[[:space:]]*\/\*/, "", line)
          if (!index(line, "*/")) open = 1
        }
      }
      close(file)
      return open
    }
    $0 ~ ENVIRON["SLASH"] || $0 ~ ENVIRON["HASH"] { next }
    $0 ~ ENVIRON["OPEN"] && $0 !~ ENVIRON["AFTER"] { next }
    $0 ~ ENVIRON["BODY"] && $0 !~ ENVIRON["AFTER"] {
      file = $0
      sub(/:[0-9]+:.*/, "", file)
      if (in_block(file, substr($0, length(file) + 2) + 0)) next
    }
    { print }
  '
}

exclude_dir_args=()
for dir in "${EXCLUDE_DIRS[@]}"; do
  exclude_dir_args+=("--exclude-dir=$dir")
done

exclude_path_args=()
for pattern in "${EXCLUDE_PATH_PATTERNS[@]}"; do
  exclude_path_args+=(-e "$pattern")
done

# scan <family-pattern> <prohibited-pattern> <include-glob>...
scan() {
  local family="$1" prohibited="$2"
  shift 2
  local include_args=()
  local glob
  for glob in "$@"; do
    include_args+=("--include=$glob")
  done
  {
    grep -rEn "${include_args[@]}" "${exclude_dir_args[@]}" \
      -e "$family" "${SCAN_DIRS[@]}" 2>/dev/null || true
    grep -rEin "${include_args[@]}" "${exclude_dir_args[@]}" \
      -e "$prohibited" "${SCAN_DIRS[@]}" 2>/dev/null || true
  }
}

raw_matches="$(
  {
    scan "$CODE_PATTERN" "$PROHIBITED_CODE_PATTERN" '*.ts' '*.tsx' '*.mts' '*.cts' '*.js' '*.jsx' '*.mjs' '*.cjs' '*.py' '*.sh'
    scan "$DATA_PATTERN" "$PROHIBITED_DATA_PATTERN" '*.json' '*.yaml' '*.yml' '*.toml'
  } | drop_comment_lines | awk '!seen[$0]++'
)"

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
