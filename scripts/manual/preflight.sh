#!/usr/bin/env bash
# Check prerequisites for manual test targets (ollama | mlx | e2e | nfr).
# Outputs one line per check:
#   OK <item>
#   MISSING <item> -> <remediation command>
# Exits 0 if all checks pass, 3 if any check is MISSING, 2 on usage error.
set -uo pipefail

usage() {
  echo "Usage: bash scripts/manual/preflight.sh <ollama|mlx|e2e|nfr>" >&2
  exit 2
}

if [ "$#" -ne 1 ]; then
  usage
fi

target="$1"
case "$target" in
  ollama|mlx|e2e|nfr) ;;
  *)
    echo "preflight: unknown target '${target}' (expected: ollama, mlx, e2e, nfr)" >&2
    usage
    ;;
esac

REPO_ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
MODEL_ALLOWLIST="${REPO_ROOT}/packages/config/src/model-allowlist.ts"

missing_count=0

ok() {
  printf 'OK %s\n' "$1"
}

missing() {
  printf 'MISSING %s -> %s\n' "$1" "$2"
  missing_count=$((missing_count + 1))
}

ollama_base="${OLLAMA_BASE_URL:-http://127.0.0.1:11434/v1}"
mlx_base="${MLX_BASE_URL:-http://127.0.0.1:8080/v1}"
api_base="${AGENT_API_BASE_URL:-http://127.0.0.1:8000}"
doc_base="${DOC_SERVICE_BASE_URL:-http://127.0.0.1:8001}"
web_base="${WEB_BASE_URL:-http://127.0.0.1:3000}"
inngest_base="${INNGEST_BASE_URL:-http://127.0.0.1:8288}"
ram_profile="${LOCAL_RAM_PROFILE:-16gb}"
min_free_mib="${MANUAL_MIN_FREE_MEM_MIB:-4096}"

ollama_profile="${LLM_PROFILE_FAST:-}"
ollama_model="${OLLAMA_MODEL:-}"
if [ -z "$ollama_model" ] && [[ "$ollama_profile" == ollama:* ]]; then
  ollama_model="${ollama_profile#ollama:}"
fi

mlx_model="${MLX_MODEL_NAME:-}"
if [ -z "$mlx_model" ] && [[ "$ollama_profile" == mlx:* ]]; then
  mlx_model="${ollama_profile#mlx:}"
fi

get_free_memory_mib() {
  local os_name
  os_name="$(uname -s 2>/dev/null || echo unknown)"
  if [ "$os_name" = "Darwin" ]; then
    vm_stat 2>/dev/null | awk '
      /page size of/ {
        for (i = 1; i <= NF; i++) {
          if ($i == "of" && (i + 1) <= NF) {
            page_size = $(i + 1) + 0
          }
        }
      }
      /^Pages free:/ || /^Pages inactive:/ || /^Pages speculative:/ || /^Pages purgeable:/ {
        val = $NF
        gsub(/\./, "", val)
        if (val ~ /^[0-9]+$/) {
          pages += val + 0
          found = 1
        }
      }
      END {
        if (found && page_size > 0) {
          printf "%d\n", int((pages * page_size) / 1048576)
        }
      }
    '
  elif [ "$os_name" = "Linux" ]; then
    local meminfo_file="${MEMINFO_PATH:-/proc/meminfo}"
    if [ ! -r "$meminfo_file" ]; then
      return 0
    fi
    awk '
      /^MemAvailable:/ {
        if ($2 ~ /^[0-9]+$/) { avail = $2 + 0; has_avail = 1 }
      }
      /^MemFree:/ {
        if ($2 ~ /^[0-9]+$/) { mfree = $2 + 0; has_free = 1 }
      }
      /^Buffers:/ {
        if ($2 ~ /^[0-9]+$/) { bufs = $2 + 0 }
      }
      /^Cached:/ {
        if ($2 ~ /^[0-9]+$/) { cached = $2 + 0 }
      }
      END {
        if (has_avail) {
          printf "%d\n", int(avail / 1024)
        } else if (has_free) {
          printf "%d\n", int((mfree + bufs + cached) / 1024)
        }
      }
    ' "$meminfo_file" 2>/dev/null
  fi
}

check_free_memory() {
  local free_mib
  free_mib="$(get_free_memory_mib)"
  if [ -z "$free_mib" ] || ! [[ "$free_mib" =~ ^[0-9]+$ ]]; then
    missing "free_memory" "Free up memory (unable to determine available memory)"
  elif [ "$free_mib" -ge "$min_free_mib" ]; then
    ok "free_memory (${free_mib} MiB available)"
  else
    missing "free_memory" "Close unused applications to free at least ${min_free_mib} MiB (available: ${free_mib} MiB)"
  fi
}

check_ollama_backend_and_model() {
  local models_json
  models_json="$(curl -fsS --max-time 3 "${ollama_base}/models" 2>/dev/null || true)"
  if [ -n "$models_json" ]; then
    ok "ollama_backend (${ollama_base})"
  else
    missing "ollama_backend" "ollama serve"
  fi

  if [ -z "$ollama_model" ]; then
    missing "ollama_model" "Set LLM_PROFILE_FAST (see .env.example) or OLLAMA_MODEL"
  elif [ -n "$models_json" ] && printf '%s' "$models_json" | grep -Fq "\"${ollama_model}\""; then
    ok "ollama_model (${ollama_model})"
  else
    missing "ollama_model" "ollama pull ${ollama_model}"
  fi
}

check_ollama_exclusivity() {
  if [ "$ram_profile" = "16gb" ]; then
    # Any answer means a model is loaded; the list itself can be empty (see mlx_model_answers).
    if curl -fsS --max-time 3 "${mlx_base}/models" >/dev/null 2>&1; then
      missing "mlx_stopped" "Stop the MLX server before running Ollama on 16gb profile"
    else
      ok "mlx_stopped"
    fi
  else
    ok "ram_profile_exclusivity (${ram_profile} allows coexistence)"
  fi
}

check_mlx_host() {
  local os_name arch
  os_name="$(uname -s 2>/dev/null || echo unknown)"
  arch="$(uname -m 2>/dev/null || echo unknown)"
  if [ "$os_name" = "Darwin" ] && [ "$arch" = "arm64" ]; then
    ok "apple_silicon (${os_name} ${arch})"
  else
    missing "apple_silicon" "MLX requires an Apple Silicon Mac (Darwin arm64; found ${os_name} ${arch})"
  fi

  if [ "$os_name" = "Darwin" ]; then
    local macos major
    macos="$(sw_vers -productVersion 2>/dev/null || echo 0)"
    major="${macos%%.*}"
    if [[ "$major" =~ ^[0-9]+$ ]] && [ "$major" -ge 15 ]; then
      ok "macos_version (${macos})"
    else
      missing "macos_version" "Upgrade to macOS 15 or later for MLX (found ${macos})"
    fi
  else
    missing "macos_version" "MLX requires macOS 15 or later on Apple Silicon"
  fi
}

# Ask for one token instead of reading /v1/models: mlx-lm lists only models that have a
# weight index file, so a working model whose weights are a single file is never listed.
mlx_model_answers() {
  curl -fsS --max-time 120 -H "Content-Type: application/json" \
    -d "{\"model\":\"${mlx_model}\",\"messages\":[{\"role\":\"user\",\"content\":\"ping\"}],\"max_tokens\":1}" \
    "${mlx_base}/chat/completions" 2>/dev/null | grep -Fq '"choices"'
}

check_mlx_backend_and_model() {
  local models_json
  models_json="$(curl -fsS --max-time 3 "${mlx_base}/models" 2>/dev/null || true)"
  if [ -n "$models_json" ]; then
    ok "mlx_backend (${mlx_base})"
  else
    missing "mlx_backend" "mise run mlx:serve"
  fi

  if [ -z "$mlx_model" ]; then
    missing "mlx_model" "Set MLX_MODEL_NAME (see .env.example)"
  elif ! grep -Fq "\"mlx:${mlx_model}\"" "$MODEL_ALLOWLIST"; then
    # The server loads, and may download, any model a request names.
    missing "mlx_model" "Set MLX_MODEL_NAME to an allowlisted MLX model (see .env.example)"
  elif [ -n "$models_json" ] && mlx_model_answers; then
    ok "mlx_model (${mlx_model})"
  else
    missing "mlx_model" "mise run mlx:serve"
  fi
}

check_mlx_exclusivity() {
  if [ "$ram_profile" = "16gb" ]; then
    local ollama_root ps_json compact
    ollama_root="${ollama_base%/v1}"
    ps_json="$(curl -fsS --max-time 3 "${ollama_root}/api/ps" 2>/dev/null || true)"
    compact="$(printf '%s' "$ps_json" | tr -d '[:space:]')"
    if [ -z "$compact" ] || printf '%s' "$compact" | grep -Fq '"models":[]'; then
      ok "ollama_stopped"
    else
      missing "ollama_stopped" "ollama ps && ollama stop <model>"
    fi
  else
    ok "ram_profile_exclusivity (${ram_profile} allows coexistence)"
  fi
}

check_infra_and_services() {
  local running_services
  running_services="$(docker compose ps --status running --services 2>/dev/null || docker ps --format '{{.Names}}' 2>/dev/null || true)"

  if printf '%s\n' "$running_services" | grep -qi "azurite"; then
    ok "infra_azurite"
  else
    missing "infra_azurite" "mise run dev:infra"
  fi

  if printf '%s\n' "$running_services" | grep -qi "inngest"; then
    ok "infra_inngest"
  else
    missing "infra_inngest" "mise run dev:infra"
  fi

  if curl -fsS --max-time 3 "${api_base}/health" >/dev/null 2>&1; then
    ok "api_health (${api_base}/health)"
  else
    missing "api_health" "mise run dev:api"
  fi

  if curl -fsS --max-time 3 "${doc_base}/health" >/dev/null 2>&1; then
    ok "doc_health (${doc_base}/health)"
  else
    missing "doc_health" "mise run dev:doc"
  fi

  if curl -fsS --max-time 3 "${web_base}" >/dev/null 2>&1; then
    ok "web_health (${web_base})"
  else
    missing "web_health" "mise run dev:web"
  fi

  local gql_resp
  gql_resp="$(curl -fsS --max-time 3 -H "Content-Type: application/json" \
    -d '{"query":"{ functions { slug } }"}' "${inngest_base}/v0/gql" 2>/dev/null || true)"
  if printf '%s' "$gql_resp" | grep -Fq "document-review-workflow"; then
    ok "worker_registered"
  else
    missing "worker_registered" "mise run dev:worker"
  fi
}

check_playwright_browser() {
  local os_name default_cache pw_cache
  os_name="$(uname -s 2>/dev/null || echo unknown)"
  if [ "$os_name" = "Darwin" ]; then
    default_cache="${HOME}/Library/Caches/ms-playwright"
  else
    default_cache="${HOME}/.cache/ms-playwright"
  fi
  pw_cache="${PLAYWRIGHT_BROWSERS_PATH:-${default_cache}}"

  if [ -d "$pw_cache" ] && find "$pw_cache" -maxdepth 2 -name 'chromium*' 2>/dev/null | grep -q .; then
    ok "playwright_browser (${pw_cache})"
  else
    missing "playwright_browser" "pnpm --filter @starter/web exec playwright install chromium"
  fi
}

case "$target" in
  ollama)
    check_ollama_backend_and_model
    check_free_memory
    check_ollama_exclusivity
    ;;
  mlx)
    check_mlx_host
    # Before the model check: its completion takes several hundred MiB for a few seconds.
    check_free_memory
    check_mlx_backend_and_model
    check_mlx_exclusivity
    ;;
  e2e)
    check_infra_and_services
    check_playwright_browser
    check_free_memory
    ;;
  nfr)
    check_infra_and_services
    check_free_memory
    if [[ "$ollama_profile" == mlx:* ]]; then
      check_mlx_backend_and_model
    else
      check_ollama_backend_and_model
    fi
    ;;
esac

if [ "$missing_count" -gt 0 ]; then
  exit 3
fi
exit 0
