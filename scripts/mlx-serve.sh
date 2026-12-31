#!/usr/bin/env bash
# Start an isolated Apple Silicon MLX model server via uvx (not in uv.lock).
#
#   MLX_MODEL_NAME=<allowed-mlx-model> bash scripts/mlx-serve.sh mlx-lm   [server args...]
#   MLX_MODEL_NAME=<allowed-mlx-model> bash scripts/mlx-serve.sh vllm-mlx [server args...]
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
MLX_LM_VERSION=0.32.2
VLLM_MLX_VERSION=0.7.0
port="${MLX_PORT:-8080}"

die() {
  echo "mlx-serve: $1" >&2
  exit 1
}

[ "$(uname -s)" = "Darwin" ] && [ "$(uname -m)" = "arm64" ] \
  || die "needs an Apple Silicon Mac (run on macOS directly, not inside Docker)."
macos="$(sw_vers -productVersion)"
[ "${macos%%.*}" -ge 15 ] || die "needs macOS 15 or later (found ${macos})."

server="${1:-mlx-lm}"
[ "$#" -gt 0 ] && shift

if [ "$#" -gt 0 ] && [ "${1#-}" = "$1" ]; then
  die "positional model override is not permitted; set MLX_MODEL_NAME or LLM_PROFILE_FAST (mlx:...) from the allowlist."
fi

for arg in "$@"; do
  case "$arg" in
    --model|--model=*)
      die "passing --model directly is not permitted; set MLX_MODEL_NAME or LLM_PROFILE_FAST (mlx:...)."
      ;;
  esac
done

model=""
if [ -n "${MLX_MODEL_NAME:-}" ]; then
  model="${MLX_MODEL_NAME}"
elif [[ "${LLM_PROFILE_FAST:-}" == mlx:* ]]; then
  model="${LLM_PROFILE_FAST#mlx:}"
else
  die "set MLX_MODEL_NAME (or LLM_PROFILE_FAST=mlx:<model>) to an allowlisted MLX model."
fi

validate_mlx_model() {
  local candidate="$1"
  local api_dir="${REPO_ROOT}/services/api"
  local -a py_cmd
  if [ -x "${api_dir}/.venv/bin/python" ]; then
    py_cmd=("${api_dir}/.venv/bin/python")
  else
    py_cmd=(uv run --directory "${api_dir}" python)
  fi
  if ! PYTHONPATH="${api_dir}" "${py_cmd[@]}" - "$candidate" <<'PY'
import sys
from app.config.settings import ALLOWED_CHAT_MODELS, Settings

model = sys.argv[1]
spec = f"mlx:{model}"
Settings.validate_model_allowlist(spec)
if spec not in ALLOWED_CHAT_MODELS:
    raise SystemExit(f"Model '{spec}' is not permitted by ALLOWED_CHAT_MODELS.")
PY
  then
    die "model '${candidate}' is not permitted by ALLOWED_CHAT_MODELS."
  fi
}

validate_mlx_model "$model"

echo "mlx-serve: Stop Ollama models first on 16GB RAM ('ollama ps' -> 'ollama stop <model>')." >&2

uvx_args=(--python 3.13 --exclude-newer "24 hours")
case "$server" in
  mlx-lm)
    exec uvx "${uvx_args[@]}" --from "mlx-lm==${MLX_LM_VERSION}" mlx_lm.server \
      --model "$model" --host 127.0.0.1 --port "$port" --max-tokens 8192 "$@"
    ;;
  vllm-mlx)
    exec uvx "${uvx_args[@]}" --from "vllm-mlx==${VLLM_MLX_VERSION}" vllm-mlx serve "$model" \
      --host 127.0.0.1 --port "$port" \
      --enable-auto-tool-choice --tool-call-parser "${MLX_TOOL_CALL_PARSER:-granite}" "$@"
    ;;
  *)
    die "unknown server '${server}' (mlx-lm | vllm-mlx)."
    ;;
esac
