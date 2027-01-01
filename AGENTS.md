# AGENTS.md

This file provides guidance to coding agents when working with code in this repository.

## Overview

Polyglot Agentic AI starter monorepo: a TypeScript side (pnpm workspace: `apps/web`, `apps/worker`, `packages/*`) and two independent Python services (`services/api`, `services/doc`), each with its own `.python-version`, `pyproject.toml` and `uv.lock`. Everything is pinned and driven through `mise`; do not run bare tools.

## Commands

All entry points are `mise run <task>` (see `mise.toml`). `mise run gate` is the full local gate (lint:ts, lint:py, test:ts, test:py, test:scripts, guard:policy, contracts:check, test:integration); `mise run ci` is an alias.

- `mise run setup` — install TS + both Python services' dependencies
- `mise run lint:ts` — `biome check .` + `pnpm -r run typecheck` (TypeScript 7)
- `mise run lint:py` — ruff check, ruff format --check, pyright (strict) for both services
- `mise run test:ts` / `mise run test:py` — vitest / pytest (Python tests are hermetic, `HF_HUB_OFFLINE=1`); both fail on skipped tests or coverage below the floor
- `mise run test:integration` — the Worker's real code against both Python services on loopback ports, with a fake model
- `mise run test:manual:ollama` / `:mlx` / `:e2e` / `:nfr` — need live backends, never part of the gate. Results go to `manual-results/`; exit code 3 means `NOT_RUN` (missing prerequisites), not success
- `mise run guard:policy` — `scripts/forbid-model-ids.sh` + `scripts/check-origin-policy.py` + `scripts/check-allowlist-sync.py`
- `mise run contracts:gen` — regenerate the OpenAPI/SSE contract snapshots and TS types (see below)
- `mise run dev:infra` (Postgres 18 + pgvector, Valkey, Azurite via docker compose), `dev:api` (:8000), `dev:doc` (:8001), `dev:web`, `dev:worker`, `mlx:serve`
- Format TS: `pnpm run format` (Biome, 2-space, 100 cols, double quotes)

Single tests:

- TS: `pnpm --filter @starter/schemas exec vitest run tests/contract-drift.spec.ts` (or `-t "<name>"`)
- Python: `uv run --directory services/api pytest --no-cov tests/test_api.py::<test_name>` (same for `services/doc`; without `--no-cov` a partial run fails the coverage floor)

## Architecture

Four cooperating processes. `services/api` owns all job state; the web app and worker reach it only through `packages/service-clients`:

- `apps/web` (Next.js 16, AI SDK 7) — BFF and screens (submit, job status, approvals, local-only dev identity). `POST /api/jobs` registers the job, stores the file, and sends `job/requested` to Inngest.
- `apps/worker` (Inngest) — durable `document-review-workflow`: parse (services/doc) → analyze (services/api) → wait for HITL → commit. It waits in rounds of at most 1 hour until a fixed 7-day deadline and reads the ledger after each round: the `job/approval.decided` event only wakes it up, the ledger decides.
- `services/doc` (FastAPI + Docling + LlamaIndex) — `/api/v1/parse`: extension allowlist, size cap, temp-dir staging, singleton `DocumentConverter`, pinned OCR (`tesseract` or `ocrmac` only), HybridChunker.
- `services/api` (FastAPI + Pydantic AI) — `/api/v1/proposals/analyze` combines deterministic rules (`app/rules/engine.py`, never delegated to an LLM) with an LLM assessment (`app/agents/document_analyzer.py`; any failure becomes `manual_review`). `/api/v1/approvals/decide` enforces separation of duties (requester ≠ approver) and single-use tokens in `app/hitl/approvals.py`, then appends to a hash-chained ledger. Jobs and ledger live in memory behind repository protocols.
- `packages/service-clients` — typed HTTP clients for both services (`Result` values instead of exceptions, retriable or not), caller-context headers, blob URIs and stores.

### Contract flow (FastAPI is the source of truth)

`services/api` Pydantic models → `app.export_contracts` writes `api-service.openapi.snapshot.json` and `api-service.sse-events.schema.json` into `packages/schemas/src/generated/` → `openapi-typescript` generates TS types. `packages/schemas` pins `typescript@6.0.3` locally (openapi-typescript needs the TS6 compiler API) while the rest of the repo uses TS 7. CI re-runs `scripts/sync-contracts.sh` and fails on `git diff packages/schemas/src/generated`, so commit regenerated output whenever API models or routes change. Hand-written, engine-independent Zod workflow/HITL schemas live in `packages/schemas/src/workflows.ts` and must not import Inngest. Monetary amounts are serialized decimal strings, never floats.

`packages/schemas` and `packages/config` are source-only packages (exports map to `./src/*.ts`; their `typecheck` is a no-op, checked via consumers). Worker runs TS directly via `node --experimental-strip-types`, so use `.ts` extensions in relative imports.

### LLM routing and policy guards

- Models are selected by logical profile (`fast`, `reasoning`) from `LLM_PROFILE_FAST` / `LLM_PROFILE_REASONING` (`provider:model`), local-first (Ollama/MLX, 16–24 GB machines) and switchable to Azure/Anthropic/Google via env only.
- Structured output with local Ollama/MLX must use `ToolOutput` (name `final_result`); combining `response_format` with tools returns HTTP 400 on Ollama.
- Only US/EU/JP-origin models, embeddings and OCR engines are allowed. The allowlists are duplicated in three places that must be kept in sync: `packages/config/src/model-allowlist.ts`, `services/api/app/config/settings.py`, `services/doc/app/config.py`. Settings validators reject anything outside them.
- Only `services/api/app/llm/factory.py` and `apps/web/src/lib/ai/registry.ts` may import a model SDK (Ruff `TID251`, Biome `noRestrictedImports`); the factory checks the allowlist again before building a model. When you add a model SDK dependency, add it to both lists.
- `forbid-model-ids.sh` fails the build on known model names anywhere in `apps/`, `packages/`, `services/`, `scripts/` and root config files, comments included, outside those config files, tests and Markdown. It is a tripwire for accidents, not the boundary: don't extend it to chase obfuscated spellings. `check-origin-policy.py` bans prohibited model tokens in config files and RapidOCR/PaddleOCR packages in `uv.lock`. Never add Chinese/Russian-origin models or OCR engines, and don't enable Docling auto-OCR.

## Conventions

- The project constitution (`.sdd/memory/constitution.md`) holds the non-negotiable principles (origin policy, deterministic gates over LLM output, SoD/HITL, contract SSOT, strict typing and decimal-string money, test discipline with 80% branch coverage on business logic); it wins over this file on conflict.
- Python 3.14, pyright `strict`, ruff with Google-style docstrings required on public items (tests exempt), max complexity 10.
- Biome lint: `noExplicitAny` is an error.
- pnpm supply-chain settings (`minimumReleaseAge`, `blockExoticSubdeps`, `strictDepBuilds`) are enforced in `pnpm-workspace.yaml`; new build scripts need an explicit permission entry there.
- `.env.example` holds placeholder values only (allowlisted in `.gitleaks.toml`); copy to `.env` locally.
- PRs use merge commits (no squash/rebase) to preserve gitleaks fingerprints tied to commit SHAs.
