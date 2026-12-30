#!/usr/bin/env bash
# Start an isolated Apple Silicon MLX model server via uvx (not in uv.lock).
#
#   bash scripts/mlx-serve.sh mlx-lm   [model] [server args...]
#   bash scripts/mlx-serve.sh vllm-mlx [model] [server args...]
set -euo pipefail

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

model="${MLX_MODEL_NAME:-ibm-granite/granite-4.2-8b-q4-mlx}"
if [ "$#" -gt 0 ] && [ "${1#-}" = "$1" ]; then
  model="$1"
  shift
fi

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
      --enable-auto-tool-choice --tool-call-parser "${MLX_TOOL_CALL_PARSER:-qwen3_coder}" "$@"
    ;;
  *)
    die "unknown server '${server}' (mlx-lm | vllm-mlx)."
    ;;
esac
