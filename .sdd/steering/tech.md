# Technology

技術判断と規約の永続メモリ（依存の網羅リストではない）。

## Stack

| Layer | Choice | Notes |
|-------|--------|-------|
| Runtime | Node 26 / Python 3.14 | `mise.toml` で固定。services 別に `.python-version` を持つ |
| Web / BFF | Next.js 16, Vercel AI SDK 7, Zod | `apps/web`。`POST /api/jobs` が入口 |
| Workflow | Inngest v4（Connect worker） | `apps/worker`。最大 1 時間ごとの周回で台帳を確認する HITL 待機。Dev Server は docker compose |
| Backend | FastAPI + Pydantic（`services/api`, `services/doc`） | 独立した `pyproject.toml` / `uv.lock` |
| LLM | Pydantic AI。Ollama / MLX → Azure / Anthropic / Google | 論理プロファイルで解決 |
| Doc parsing | Docling + LlamaIndex（HybridChunker） | OCR は `tesseract` / `ocrmac` のみ |
| Data store | Postgres 18 + pgvector, Valkey, Azurite（docker compose） | 現状アプリは未使用（InMemory）。永続化は次 spec |
| Lint / format | Biome（TS）、Ruff + Pyright strict（Py） | Biome: 2 space・100 桁・double quote |
| Testing | Vitest / pytest（hermetic: `HF_HUB_OFFLINE=1`） | 結合テストは 2 つの FastAPI を `127.0.0.1` の子プロセスで起動し、`@inngest/test` で Worker の実コードを通す（モデルとパーサはフェイク） |
| Tooling | mise → uv / pnpm | 素のツールを直接叩かない |

## Key Decisions

- **契約 SSOT は FastAPI** — `services/api` の Pydantic モデルから OpenAPI/SSE スナップショットを出力し、
  `openapi-typescript` で TS 型を生成。CI が `packages/schemas/src/generated` の差分で失敗する。
  API モデル・ルートを変えたら再生成して commit する。
- **`packages/schemas` は `typescript@6.0.3` を局所固定** — openapi-typescript が TS6 の compiler API を要するため。
  他は TS 7。
- **エンジン非依存の Zod スキーマ** — ワークフロー/HITL スキーマ（`workflows.ts`）は Inngest を import しない。
- **金額は 10 進文字列** — float で運ばない。
- **ToolOutput 必須（ローカルモデル）** — Ollama/MLX で構造化出力する際は `ToolOutput`（名前 `final_result`）。
  `response_format` とツールの併用は Ollama で HTTP 400。
- **決定論ルールは LLM に委ねない** — `app/rules/engine.py`。
- **HITL 台帳は Repository 越し** — 現状は InMemory 実装（ハッシュ連鎖）。SoD とトークン単回消費は `app/hitl/approvals.py` が強制する。
- **認可入力は RequestContext** — `tenant_id` / `actor_id` / `roles`。SoD はリクエスト本文の自己申告ではなく
  context から判定する。開発ではヘッダー注入のスタブ。
- **サプライチェーン防御** — pnpm の `minimumReleaseAge` / `blockExoticSubdeps` / `strictDepBuilds`、
  Dependabot（cooldown）、CodeQL、Dependency Review、日次セキュリティ診断、gitleaks。

## Conventions

- **Typing**: TS は `noExplicitAny` がエラー。Python は pyright `strict`。
- **Docstring**: Python の公開要素に Google スタイル必須（tests は除外）。ruff の最大複雑度 10。
- **Model IDs**: モデル ID リテラルは設定 SSOT 以外に書かない。許可リストは次の 3 箇所を同期させる:
  `packages/config/src/model-allowlist.ts` / `services/api/app/config/settings.py` / `services/doc/app/config.py`。
  `scripts/forbid-model-ids.sh` と `scripts/check-origin-policy.py` が強制する。
- **TS imports**: worker は `node --experimental-strip-types` で直接実行するため相対 import は `.ts` 拡張子付き。
  `packages/schemas` / `packages/config` は source-only（exports は `./src/*.ts`、typecheck は消費側で）。
- **Env**: `.env.example` はプレースホルダのみ。実値は `.env`（commit しない）。
- **Commands**: `mise run <task>` を優先。次点で `uv run --directory services/<svc>` / `pnpm exec`。
- **Gate command**: `mise run gate`（lint:ts, lint:py, test:ts, test:py, test:scripts, guard:policy, contracts:check, test:integration）。`mise run ci` は別名。
- **Preflight command**: none（`mise run dev:infra` は手動確認用の依存サービス起動）。
- **Git**: PR は merge commit（squash / rebase 禁止。gitleaks 指紋がコミット SHA に紐づくため）。

## Constraints

- 開発端末 16〜24GB RAM 前提。ローカルモデルは 1 つずつ（MLX 利用時は Ollama を止める）。`DOC_MAX_CONCURRENCY=1`。
- US/EU/JP オリジンのモデル・埋め込み・OCR のみ。Docling の auto-OCR は有効化しない。
- Settings validator が許可リスト外の指定を拒否する。回避しない。
- InMemory 台帳は再起動で消え、消費済みトークンが再利用可能になる（既知の制限。docs に明記する）。
