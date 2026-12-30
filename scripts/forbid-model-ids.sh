#!/usr/bin/env bash
# forbid-model-ids.sh — hardcoded LLM model-ID detection gate.
#
# Model IDs live in packages/config/src/model-allowlist.ts (TS SSOT) and
# services/*/app/config*.py (Python SSOT). Assignment-form literals anywhere
# else under apps/**, packages/**, or services/** fail the gate.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

PATTERN='[:=]\s*"[a-zA-Z0-9_./:-]*(claude-[a-z0-9]|gpt-[0-9]|granite[0-9]|gemma[0-9]|llama-?[0-9]|gemini-[0-9]|qwen[0-9]|deepseek|mistral-[a-z0-9])'

matches="$(
  grep -rEn \
    --include='*.ts' --include='*.tsx' --include='*.py' \
    --exclude-dir=node_modules --exclude-dir=.next --exclude-dir=dist \
    --exclude-dir=.venv --exclude-dir=__pycache__ \
    --exclude-dir=.pytest_cache --exclude-dir=.ruff_cache --exclude-dir=.mypy_cache \
    -E "$PATTERN" \
    apps packages services 2>/dev/null \
    | grep -vE '(^|/)packages/config/' \
    | grep -vE '(^|/)services/api/app/config/' \
    | grep -vE '(^|/)services/doc/app/config\.py:' \
    | grep -vE '\.spec\.(ts|tsx):' \
    | grep -vE '(^|/)tests/' \
    || true
)"

if [ -n "$matches" ]; then
  echo "ERROR [forbid-model-ids]: Hardcoded LLM model ID detected outside allowlist SSOT:"
  echo ""
  echo "$matches"
  echo ""
  echo "Move model IDs into packages/config/src/model-allowlist.ts or services/*/app/config*."
  exit 1
fi

echo "OK [forbid-model-ids]: No hardcoded model IDs found."
