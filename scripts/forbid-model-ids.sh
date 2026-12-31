#!/usr/bin/env bash
# forbid-model-ids.sh — lint against model IDs written outside the allowlists.
#
# This is a tripwire for accidents, not the policy boundary. What keeps an unapproved
# model from running is the allowlist check at runtime (Settings and factory.py in
# services/api, assertAllowedChatModel in packages/config) plus the lint rules that let
# only factory.py and registry.ts import a model SDK (Ruff TID251, Biome
# noRestrictedImports). Do not grow this script to chase obfuscated spellings.
#
# It matches known names on any line, comments included, and does not parse languages.
# Names come from the TypeScript allowlist, check-origin-policy.py, and MODEL_FAMILIES.
# Exit codes: 0 = clean, 1 = model ID found, 2 = the scan itself could not be trusted.
set -euo pipefail

die() {
  echo "ERROR [forbid-model-ids]: $1" >&2
  exit 2
}

REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
ROOT="$REPO_ROOT"

while [ "$#" -gt 0 ]; do
  case "$1" in
    --root)
      [ -n "${2:-}" ] || die "--root requires a directory argument."
      ROOT="$2"
      shift 2
      ;;
    *) die "Unknown argument: $1 (usage: $0 [--root DIR])" ;;
  esac
done

[ -d "$ROOT" ] || die "Root directory does not exist: $ROOT"

SCOPE=(
  "apps" "packages" "services" "scripts"
  ":(glob)*.json" ":(glob)*.toml" ":(glob)*.yaml" ":(glob)*.yml"
)

# Git pathspecs, so an exclusion can only ever match a path, never the text of a line.
# Files ignored by .gitignore (node_modules, .venv, build output) are not scanned.
# Every entry MUST have an immediately preceding "# Reason:" comment.
EXCLUDES=(
  # Reason: TypeScript model allowlist SSOT
  ":(exclude,glob)packages/config/src/model-allowlist.ts"
  # Reason: Agent API Python model allowlist SSOT
  ":(exclude,glob)services/api/app/config/settings.py"
  # Reason: Document Service Python model allowlist SSOT
  ":(exclude,glob)services/doc/app/config.py"
  # Reason: generated OpenAPI/SSE contract snapshots and TypeScript types
  ":(exclude,glob)packages/schemas/src/generated/**"
  # Reason: unit and integration test suites
  ":(exclude,glob)**/tests/**"
  # Reason: TypeScript and JavaScript spec files
  ":(exclude,glob)**/*.spec.*"
  # Reason: pnpm dependency lockfile
  ":(exclude,glob)**/pnpm-lock.yaml"
  # Reason: uv Python dependency lockfile
  ":(exclude,glob)**/uv.lock"
  # Reason: prose documentation, never loaded as configuration
  ":(exclude,glob)**/*.md"
  # Reason: this gate defines the detection patterns
  ":(exclude,glob)scripts/forbid-model-ids.sh"
  # Reason: origin policy gate defines the prohibited model tokens
  ":(exclude,glob)scripts/check-origin-policy.py"
)

# Join stdin lines into a regex alternation, escaping the only metacharacter IDs use.
alternation() {
  sed 's/\./\\./g' | sort -u | paste -sd '|' -
}

allowlisted="$(
  sed -nE 's/^[[:space:]]*"[a-z_]+:([^"]+)",?$/\1/p' \
    "$REPO_ROOT/packages/config/src/model-allowlist.ts" | alternation
)"
prohibited="$(
  sed -n '/^PROHIBITED_MODEL_TOKENS/,/^)/s/^ *"\([^"]*\)",$/\1/p' \
    "$REPO_ROOT/scripts/check-origin-policy.py" | alternation
)"
[ -n "$allowlisted" ] || die "no model IDs could be read from model-allowlist.ts."
[ -n "$prohibited" ] || die "no prohibited tokens could be read from check-origin-policy.py."

MODEL_FAMILIES='claude-[a-z0-9]|gpt-[0-9]|granite-?[0-9]|granite-embedding|gemma[0-9]|embeddinggemma|ruri-v[0-9]|text-embedding-[0-9]|embed-v[0-9]|llama-?[0-9]|gemini-[a-z0-9]|mistral-[a-z0-9]'
PROVIDER_SPEC='(ollama|mlx|azure|anthropic|google|openai|cohere|hf_local):[a-z][a-z0-9./_-]*[0-9]'
PATTERN="(^|[^[:alnum:]])($allowlisted|$prohibited|$MODEL_FAMILIES|$PROVIDER_SPEC)"

cd "$ROOT"

files="$(git ls-files --cached --others --exclude-standard -- "${SCOPE[@]}" "${EXCLUDES[@]}")" \
  || die "could not list files; $ROOT must be inside a Git repository."
[ -n "$files" ] || die "no files to scan under $ROOT."

status=0
matches="$(
  git -c core.quotePath=off grep --untracked --no-color -nIiE -e "$PATTERN" \
    -- "${SCOPE[@]}" "${EXCLUDES[@]}"
)" || status=$?

case "$status" in
  0)
    echo "ERROR [forbid-model-ids]: Model ID found outside the allowlists:"
    echo ""
    echo "$matches"
    echo ""
    echo "Read the model from settings (LLM_PROFILE_*), or refer to it without its ID in a comment."
    exit 1
    ;;
  1) echo "OK [forbid-model-ids]: No model IDs outside the allowlists ($(wc -l <<<"$files" | tr -d ' ') files)." ;;
  *) die "git grep failed with exit code $status." ;;
esac
