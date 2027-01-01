# ベースリポジトリ設計書：`agentic-doc-starter`

- **対象リポジトリ**: `fukuchan77/agentic-doc-starter`（個人 Public → Enterprise Private 移管対応）
- **策定・実機／リファレンス照合基準日**: 2026年12月30日
- **開発端末想定スペック**: メモリ 16GB〜24GB（Apple Silicon Mac 中心、Linux / Windows WSL2 併用可）
- **参照・統合知見**: `vaz-agentic-ai-next`、`next-agentic-stack`、`pydantic-ai-sandbox`、`docling-llamaindex-pipeline` の実コード・ADR・実機検証結果（2026-12-30）を反映済み

本ドキュメントは、Agentic AI アプリケーション本番移行を見据えた汎用ポリグロット基盤 **`agentic-doc-starter`** の設計書です。個人 Public リポジトリでドメイン非依存の堅牢な土台を確立し、本格開発フェーズで Enterprise の Private リポジトリへ安全・高信頼に移管することを目的とします。

---

## 1. リポジトリ基本情報とガバナンス原則

### 1.1 基本情報

- **リポジトリ名**: `fukuchan77/agentic-doc-starter`
- **Description（English）**:
  `Production-ready polyglot Agentic AI starter: Next.js (Vercel AI SDK + Zod + Biome), Inngest durable HITL worker, and FastAPI (Pydantic AI + Docling + LlamaIndex) with OpenAPI/SSE contract sync, local-to-cloud LLM routing (Ollama/MLX → Azure/Anthropic), and enterprise governance.`
- **概要（日本語・README用）**:
  Next.js（Vercel AI SDK 7 + Zod 4 + Biome）、Inngest 耐久 HITL ワーカー、および FastAPI（Pydantic AI + Docling + LlamaIndex）を統合した、本番移行を見据えた Agentic AI ベーステンプレート。FastAPI OpenAPI / SSE スキーマを契約 SSOT とした型同期、16GB〜24GB 端末でのローカル完結検証（Ollama / MLX）から本番マルチ LLM（Azure / Anthropic 等）への透過的切替、職務分掌（SoD）対応 HITL・改ざん検知監査台帳・週次（推奨日次）セキュリティ自動診断を標準装備します。
- **推奨 Topics**:
  `agentic-ai`, `vercel-ai-sdk`, `pydantic-ai`, `fastapi`, `docling`, `llamaindex`, `inngest`, `biome`, `uv`, `pyright`, `ollama`, `mlx`, `openapi-typescript`, `zod`, `devsecops`
- **License**: MIT License（既存 `LICENSE` を維持。Enterprise 移管時の法務要件に応じて移管先で再評価）。

### 1.2 必須ガバナンス原則（4大方針）

1. **最新安定版の採用 ＋ 開発初期からの継続的な脆弱性診断・最新化**
   - ランタイムおよび主要ライブラリは開発時点の最新安定版を採用する（互換性上の既知制限がある場合のみ ADR で根拠と撤去・昇格条件を記録）。
   - 開発初日から **Dependabot（Cooldown 設定付き）＋ 日次／週次セキュリティスキャン ＋ CodeQL ＋ Dependency Review** を常時稼働させ、少なくとも週次（推奨日次）で脆弱性診断と依存最新化を実施する。
2. **欧米・日本オリジン限定ポリシー（サプライチェーン・地政学リスク対策）**
   - 採用するランタイム、フレームワーク、ミドルウェア、OCR エンジン、ローカル／クラウド LLM、Embedding モデルは、**欧米（米国・欧州・英国・カナダ等）または日本で開発・維持されているもの**に限定する。
   - **ロシア・中国などリスクが懸念される国や地域で開発・管理されているモデル・ライブラリ（例: `qwen`, `deepseek`, `glm`, `bge`, `rapidocr`, `paddleocr` 等）は一切使用しない**。
   - `scripts/forbid-model-ids.sh`（許可リスト外のモデルIDハードコード全面禁止）とオリジン許可リスト監査の二段防御で技術的に強制する。
3. **16GB〜24GB 開発端末での快適なローカル完結検証**
   - クラウド API キーなし・データ外部送信なしで全開発者が E2E 動作検証できるよう、16GB 端末実測済みのモデル設定・タイムアウト・メモリ上限を標準化する。
4. **二重保守の排除と履歴保全**
   - 移管後は対象リポジトリを唯一の正本（SSOT）とし、上流との恒常的な二重保守を行わない（`ADR-0007` の教訓）。
   - `.gitleaksignore` の指紋（コミット SHA 固定）を保全するため、PR は **merge commit** を標準とする（squash / rebase 禁止）。

---

## 2. 確定技術スタック・最新安定バージョンと既知の制限

2026年12月30日時点で調査・実機確認済みのランタイムおよび主要ライブラリ構成です。

### 2.1 JavaScript / TypeScript スタック

| レイヤー                   | 技術                                | 確定バージョン（2026-12-30時点）                               | オリジン                 | 既知の制限・運用上の確定ルール                                                                                                                                                                                       |
| :------------------------- | :---------------------------------- | :------------------------------------------------------------- | :----------------------- | :------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **ランタイム**             | Node.js                             | **`26.15.1`（Active LTS）**                                    | OpenJS（米国）           | Corepack 非同梱のため `mise` で `pnpm` を直接固定。`26.15.1` 未満は `JSON.parse` 脆弱性のため禁止。次期 Node 27 は別レーン（Prerelease Lane）で先行監視。                                                            |
| **パッケージ管理**         | pnpm                                | **`12.31.0`**                                                  | 欧州（OSS）              | `minimumReleaseAge`（3日熟成）・`blockExoticSubdeps`・`strictDepBuilds` をワークスペース全体で有効維持。                                                                                                             |
| **言語・型検査**           | TypeScript                          | **ルート `7.1.x`（`^7.0.0`）**<br>**契約生成局所隔離 `6.0.3`** | Microsoft（米国）        | **二層コンパイラ構成（`ADR-0009`）**: `openapi-typescript@7.13.0` が TS6 Compiler API に依存するため、`packages/schemas` 内のみ `typescript@6.0.3` を隔離（Dependabot で 6→7 hold）。上流の TS7 対応確認後に一本化。 |
| **Lint / Format**          | **Biome**                           | **`@biomejs/biome@2.6.12`**                                    | 欧州・米国（OSS）        | TS / TSX / JSON / CSS / Markdown / YAML を単一ツールで高速検査。TypeScript 7.1 完全対応、`biome check --staged` 対応。                                                                                               |
| **Webフレームワーク**      | Next.js                             | **`16.5.3`**                                                   | Vercel（米国）           | 2026年12月15日セキュリティ修正のため **`>=16.5.2` 必須**。Turbopack 前提。財務・証憑 API/画面は `no-store`（キャッシュ禁止）＋ `security-headers` 検証必須。                                                         |
| **UI ライブラリ**          | React / React DOM                   | **`19.3.1`**                                                   | React Foundation（米国） | `react` と `react-dom` は厳密に同一バージョン固定。AI UI コンポーネントは `shadcn/ui` 準拠（旧 `ai-elements` 単体は非推奨のため不使用）。                                                                            |
| **AI SDK（UI/対話）**      | Vercel AI SDK (`ai`)                | **`7.1.0+`**                                                   | Vercel（米国）           | ESM only / Node 22+ 必須。画面対話・`needsApproval` 契約・Generative UI に責務を限定（長時間・日跨ぎ処理は Inngest へ委譲）。                                                                                        |
| **スキーマ検証**           | Zod                                 | **`4.6.7+`**                                                   | 米国（OSS）              | ルート `zod` から import。厳格 CSP 環境では `z.compile()`（`new Function` 使用）を避ける。                                                                                                                           |
| **耐久ワークフロー**       | **Inngest（TS SDK / self-hosted）** | 最新安定版（`ADR-0005`）                                       | 米国                     | `apps/worker` が Connect（WebSocket）常駐し、日跨ぎ HITL 承認（`step.waitForEvent({ timeout: "7d" })`）・`step.run` memoize・Realtime SSE 配信を担当。ローカル開発は `inngest dev`（ゼロ依存）。                     |
| **契約自動生成**           | **`openapi-typescript`**            | **`7.13.0+`**                                                  | 欧州・米国（OSS）        | `packages/schemas` 内で隔離 TS 6.0.3 により実行。OpenAPI スナップショット＋SSE イベント JSON Schema スナップショットの Drift テストを CI 必須化。                                                                    |
| **タスク・バージョン管理** | **mise**（※`turbo.json` 不採用）    | **`mise@2026.12.x`**                                           | 米国                     | Turborepo は Python 対応未 GA のため採用せず、`mise.toml`＋`pnpm-workspace.yaml` でポリグロット全体を一元管理（`ADR-0014`）。                                                                                        |

### 2.2 Python スタック（サービス単位で `.python-version` と `uv.lock` を分離）

| レイヤー                   | 技術                        | 確定バージョン（2026-12-30時点）                                                                                    | オリジン                     | 既知の制限・運用上の確定ルール                                                                                                                                                                                                                                           |
| :------------------------- | :-------------------------- | :------------------------------------------------------------------------------------------------------------------ | :--------------------------- | :----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **ランタイム**             | Python                      | **`3.14.8+`（`>=3.14,<3.15`）**                                                                                     | PSF（米国）                  | Docling / ML 系 Wheel の 3.15 対応移行期のため **`3.14` 固定**。Python 3.15/3.16 は Prerelease Lane で先行検証し、全依存対応後に昇格。                                                                                                                                   |
| **パッケージ管理・ビルド** | uv / `uv_build`             | **`uv@0.14.0`**                                                                                                     | Astral（米国）               | **サービス別 `uv.lock` 分離**（`services/api/uv.lock` と `services/doc/uv.lock`）。Docling/PyTorch の巨大依存を API サービスと分離。CI では `uv audit`・`UV_MALWARE_CHECK=1`・`--exclude-newer` を活用。                                                                 |
| **API サーバー**           | FastAPI / Uvicorn           | **`fastapi>=0.170.4`**<br>`uvicorn[standard]>=0.54.0`                                                               | 欧州（OSS）                  | OpenAPI 3.1 スキーマ出力元（SSOT）。レートリミットは `slowapi` ではなく独自ミドルウェア（Redis/Valkey＋フォールバック対応）を採用。                                                                                                                                      |
| **データ契約・設定**       | Pydantic / Settings         | **`pydantic>=2.14.4`**<br>`pydantic-settings>=2.16.0`                                                               | Pydantic（英国・米国）       | 金額型は `Decimal`＋JSON 文字列シリアライズ必須（`float` 禁止）。                                                                                                                                                                                                        |
| **エージェント基盤**       | Pydantic AI                 | **`pydantic-ai-slim>=2.85.0`**                                                                                      | Pydantic（英国・米国）       | `pydantic-ai-slim[openai,anthropic,google]` で必要プロバイダのみ導入。**ローカルモデル併用時の構造化出力は `ToolOutput`（ツール呼び出し）方式を標準**とし、RAG では `instructions=` による role 分離を必須化。                                                           |
| **証憑解析**               | Docling                     | **`docling>=2.159.2`**                                                                                              | IBM Research（米国・スイス） | ① `DocumentConverter` はシングルトン再利用（都度生成禁止）。② OCR 自動選択禁止→`TesseractCliOcrOptions`（または macOS `OcrMacOptions`）へ明示固定。③ `allowed_formats` と拡張子で二重制限。④ `HybridChunker` に Embedding 同一トークナイザを指定。⑤ macOS Intel 非対応。 |
| **RAG / 検索**             | LlamaIndex                  | **`llama-index-core>=0.14.26`**<br>`llama-index-readers-docling>=0.5.0`<br>`llama-index-node-parser-docling>=0.5.0` | LlamaIndex（米国）           | メタパッケージ `llama-index` 不使用。欧米製インテグレーションのみ明示追加。`llama-index-embeddings-ibm` の Pydantic v1 警告は pytest `filterwarnings` で個別追跡。                                                                                                       |
| **Lint / Format**          | Ruff                        | **`ruff>=0.17.8`**                                                                                                  | Astral（米国）               | `E, W, F, I, B, BLE, UP, RUF, S, A, SIM, T20, D(Google), N, C4, C90(max=10), TC, PT` を標準有効化（FastAPI ルートのみ `TC001-003` 免除）。                                                                                                                               |
| **静的型チェッカー**       | **Pyright**（※`ty` は保留） | **`pyright>=1.1.414`**                                                                                              | Microsoft（米国）            | 初期から **`typeCheckingMode = "strict"` ＋ `reportMissingTypeStubs = false`** を採用（`llama-index-*` の `py.typed` 欠如のみ抑止）。`ty` は保留。                                                                                                                       |
| **テスト / 監査**          | Pytest / `pip-audit`        | **`pytest>=9.1.1`**<br>`pytest-asyncio>=1.4.0`<br>`pip-audit>=2.10.1`                                               | 米国・欧米（OSS）            | Hermetic テスト床（`HF_HUB_OFFLINE=1`）、`error::DeprecationWarning`、ブランチカバレッジ `branch = true` を標準化。                                                                                                                                                      |

### 2.3 ローカル推論基盤・開発ミドルウェア

| レイヤー                        | 技術                              | 確定バージョン（2026-12-30時点）                                | オリジン                 | 既知の制限・実機確認済みの運用ルール                                                                                                                                                                                                                                                                                        |
| :------------------------------ | :-------------------------------- | :-------------------------------------------------------------- | :----------------------- | :-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **ローカル LLM（常駐）**        | Ollama                            | **`v0.40.26`**                                                  | Ollama（米国・カナダ）   | `OLLAMA_NO_CLOUD=1`・`127.0.0.1:11434` バインド必須。**既知制限（2026-12-30 実機確認）**: `response_format`＋ツール同時送信で `granite4.2:8b` が HTTP 400 を返すため、構造化出力は必ず **`ToolOutput`** で受ける。`OLLAMA_CONTEXT_LENGTH=16384`（16GB 圧迫時は `8192`）。                                                   |
| **Mac 高速推論（任意）**        | Apple MLX (`mlx-lm` / `vllm-mlx`) | **`mlx-lm==0.32.2`**（推奨）<br>`vllm-mlx==0.7.0`（任意・実験） | Apple（米国）/ 米国      | **本体 `uv.lock` へ絶対に入れない**。`scripts/mlx-serve.sh` から **`uvx --python 3.13 --exclude-newer "24 hours"`** で隔離起動（macOS 15+ Apple Silicon 専用、`127.0.0.1:8080` 固定）。`vllm-mlx` 依存の `pillow` には未修正の `CVE-2026-137940` があるため通常は `mlx-lm` を推奨。`FALLBACK_ORDER` への `mlx` 登録は禁止。 |
| **RDB / ベクトルDB**            | PostgreSQL + `pgvector`           | **PostgreSQL `18.x` + `pgvector`**                              | PostgreSQL / 米国        | Azure Database for PostgreSQL とのバージョンパリティを優先し 18.x を標準採用（19 はクラウド側対応後に昇格）。Drizzle マイグレーション＋Provenance 不変条件制約を適用。                                                                                                                                                      |
| **キュー / PubSub / RateLimit** | Valkey                            | **`9.2.x`**                                                     | Linux Foundation（米国） | Redis プロトコル完全互換・BSD-3-Clause。Inngest 自己ホストバックエンド、API レートリミット、SSE Pub/Sub に利用。                                                                                                                                                                                                            |
| **Blob ストレージ模擬**         | Azurite                           | **`3.38.0`**                                                    | Microsoft（米国）        | Azure Blob API `2026-10-06` 準拠。`3.38.0` からイメージ内 `npm` 削除済み。                                                                                                                                                                                                                                                  |

---

## 3. 16GB〜24GB 開発端末向けモデル選定とオリジン統制

### 3.1 16GB〜24GB メモリバジェット設計（2026-12-30 実機確認反映）

| コンポーネント                                    | 16GB 端末（標準モード）                                                                                                                                                            | 24GB 端末（フル並列モード）                                                                                | 実測・制御パラメータ                                                                                               |
| :------------------------------------------------ | :--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | :--------------------------------------------------------------------------------------------------------- | :----------------------------------------------------------------------------------------------------------------- |
| OS / IDE / ブラウザ                               | 〜 5.5 GB                                                                                                                                                                          | 〜 6.5 GB                                                                                                  | —                                                                                                                  |
| Docker（Postgres 18 / Valkey 9.2 / Azurite 3.38） | **上限 1.35 GB**                                                                                                                                                                   | **上限 2.0 GB**                                                                                            | `docker-compose.yml` の `mem_limit`                                                                                |
| Next.js 16.5 + Inngest dev + FastAPI              | 〜 1.3 GB                                                                                                                                                                          | 〜 1.6 GB                                                                                                  | ローカル常駐                                                                                                       |
| **ローカル LLM**（Ollama または MLX 排他）        | **〜 5.5 GB**<br>・Ollama: `granite4.2:8b`（5.3GB, `ctx=8192`）<br>・MLX: `ibm-granite/granite-4.2-8b-q4-mlx`（4.95GB, **Ollama 停止時**）<br>・省メモリ: `granite4.2:3b`（2.2GB） | **〜 8.5 GB**<br>・Ollama: `granite4.2:8b`（`ctx=16384`）<br>・または `gemma4:e4b-mlx`（9.5GB, 24GB 推奨） | `OLLAMA_MAX_LOADED_MODELS=1` (16GB) / `2` (24GB)<br>`CHAT_REQUEST_TIMEOUT=180`<br>MLX 起動時は事前に `ollama stop` |
| **Embedding**                                     | **〜 0.8 GB**（オンデマンド）                                                                                                                                                      | **〜 0.8 GB**（常駐可）                                                                                    | `granite-embedding-311m-multilingual-r2`（623MB）                                                                  |
| **Docling Service (`services/doc`)**              | **〜 1.5 GB**（並列度 `1`）                                                                                                                                                        | **〜 2.5 GB**（並列度 `2`）                                                                                | `DocumentConverter` シングルトン再利用・`DOC_MAX_CONCURRENCY=1`                                                    |
| **合計ピーク目安**                                | **約 14.5〜15.5 GB（実機検証済）**                                                                                                                                                 | **約 19.5〜21.5 GB（余裕あり）**                                                                           | —                                                                                                                  |

注: 各行の上限値を単純に合計すると、16GB は約 15.95GB、24GB は約 21.9GB になり、上の合計ピーク目安より大きい。

### 3.2 ローカル LLM 採用マトリクス

| モデル                                  | バックエンド           | オリジン / ライセンス            | サイズ  | 実機確認結果（2026-12-30）と運用ポイント                                                                                                 | 採用区分                        |
| :-------------------------------------- | :--------------------- | :------------------------------- | :------ | :--------------------------------------------------------------------------------------------------------------------------------------- | :------------------------------ |
| **`granite4.2:8b`**                     | Ollama                 | IBM Research（米国）/ Apache-2.0 | 5.3 GB  | **`ToolOutput` 方式で E2E 通過確認済**。同一モデルで Thinking ON/OFF 切替可能（16GB 端末で `fast`/`reasoning` を単一ロード共有可）。     | **★ 標準デフォルト（Ollama）**  |
| **`ibm-granite/granite-4.2-8b-q4-mlx`** | `mlx-lm`（`uvx` 隔離） | IBM Research（米国）/ Apache-2.0 | 4.95 GB | **16GB RAM 実機で E2E 通過確認済（37.59s）**。`--max-tokens 8192` 必須、高速化時は `--chat-template-args '{"enable_thinking": false}'`。 | **★ 標準デフォルト（Mac MLX）** |
| **`granite4.2:3b`**                     | Ollama                 | IBM Research（米国）/ Apache-2.0 | 2.2 GB  | 16GB 端末で IDE＋Docker＋Docling をフル同時稼働する際の超軽量フォールバック。                                                            | **★ 16GB 省メモリ枠**           |
| **`gemma4:e2b-mlx`**                    | Ollama                 | Google（米国）/ Gemma            | 7.4 GB  | **16GB RAM / 100% GPU / `ctx=4096` で `ToolOutput` E2E 通過確認済**。                                                                    | **○ 16GB 比較候補**             |
| **`gemma4:e4b-mlx`**                    | Ollama                 | Google（米国）/ Gemma            | 9.5 GB  | 16GB + `ctx=16384` はメモリ収まり未確認のため **24GB+ 端末向け比較候補** とする。                                                        | **○ 24GB+ 高精度比較枠**        |

### 3.3 ローカル Embedding 採用方針（`granite-embedding-311m-multilingual-r2`）

| モード                        | モデル                                                                                   | バックエンド                                                              | 仕様・既知の制限                                                                                                                                                                                                   | 推奨用途                        |
| :---------------------------- | :--------------------------------------------------------------------------------------- | :------------------------------------------------------------------------ | :----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | :------------------------------ |
| **Mode A（本命・推奨）**      | **`ibm-granite/granite-embedding-311m-multilingual-r2`**                                 | `services/doc` 内 `sentence-transformers`（IBM 公式 HF リポジトリ直取得） | Apache-2.0 / 311M / **32K 長文** / 768次元（Matryoshka 可）/ 623MB / 日本語高精度。**既知制限**: Ollama 公式 `:311m` タグ未提供のため、未検証コミュニティ変換 GGUF の `ollama pull` は禁止し公式 HF から直接利用。 | **標準開発・長文証憑 RAG 本命** |
| **Mode B（Ollama 単体完結）** | **`embeddinggemma`**（Google・米国）<br>または **`granite-embedding:278m`**（IBM・米国） | Ollama 公式ライブラリ                                                     | `granite-embedding:278m` は **512 トークン上限** のため、必ず `HybridChunker`（`chunk_max_tokens <= 400`）で分割し Ollama の無言切り捨てを防止する（`parsing.py` 実績パターン）。                                  | Ollama 単体での最速疎通時       |
| **Mode C（日本語評価比較）**  | **`cl-nagoya/ruri-v3-310m`**（名古屋大学・日本）                                         | `sentence-transformers`                                                   | 日本語社内規程・経理用語の RAG 検索評価（Evals）ベンチマーク比較用。                                                                                                                                               | RAG 評価比較                    |

※ Ollama 公式ライブラリに `granite-embedding:311m`（R2）が正式追加され次第、Mode B も `granite-embedding:311m` へ統一する。

### 3.4 二段防御によるモデルハードコード＆オリジン統制

1. **ハードコード全面禁止ゲート（`scripts/forbid-model-ids.sh`）**:
   - 許可リスト正本（`packages/config/src/model-allowlist.ts`, `packages/schemas/src/env.ts`, `services/*/app/config.py`）およびテストコード以外で、**代入形式（`[:=]\s*"...`）によるあらゆる LLM モデル ID の直接記述を禁止**（docstring 例示の誤検知なし）。
2. **禁止オリジン＆OCR パッケージ監査（`scripts/check-origin-policy.py`）**:
   - 許可リスト正本・`.env.example`・設定ファイルに中国・ロシア系モデル（`qwen*`, `deepseek*`, `glm*`, `bge*`, `kimi*`, `minimax*`, `yi*`, `internlm*`, `baichuan*`, `yandex*`, `gigachat*`, `kandinsky*`）が含まれていないこと（`scripts/mlx-serve.sh` の `vllm-mlx` パーサー名引数のみ明示除外）。
   - すべての `uv.lock` に禁止 OCR パッケージ（`rapidocr`, `rapidocr-onnxruntime`, `paddleocr`, `paddlepaddle`）が直接・推移的依存として混入していないこと。
   - `services/doc` の Docling 初期化コードで `OcrAutoOptions` が使用されていないこと。

---

## 4. マルチ LLM プロバイダ抽象化と実行責務分担

### 4.1 論理プロファイルによるローカル ⇔ 本番シームレス切替

| 論理プロファイル | 用途                                     | ローカル既定（16GB〜24GB）                                                                                | 本番候補（ユースケース別・欧米/日本限定）                                      |
| :--------------- | :--------------------------------------- | :-------------------------------------------------------------------------------------------------------- | :----------------------------------------------------------------------------- |
| **`fast`**       | 定型証憑の構造化抽出・一次分類・軽量対話 | `ollama:granite4.2:8b`（Thinking OFF）<br>※MLX時 `mlx:ibm-granite/granite-4.2-8b-q4-mlx`                  | `azure:gpt-5-mini` / `anthropic:claude-haiku` / `google:gemini-flash`          |
| **`reasoning`**  | 複雑規程照合・例外案件判定・根拠要約     | `ollama:granite4.2:8b`（Thinking ON）<br>※24GB時 `ollama:gemma4:e4b-mlx` 可                               | `azure:gpt-5` / `anthropic:claude-sonnet` / `google:gemini-pro`                |
| **`embedding`**  | 社内規程・過去事例のハイブリッド検索     | `hf-local:ibm-granite/granite-embedding-311m-multilingual-r2`<br>（Ollama単体時 `ollama:embeddinggemma`） | `azure:text-embedding-3-large` / `cohere:embed-v4` / `vertex:gemini-embedding` |

### 4.2 4プロセスの責務分担と非同期・HITL アーキテクチャ

```text
[apps/web (Next.js 16.5 + AI SDK 7)]
   │  ├── 画面対話 / 根拠Q&A / 証憑ハイライトUI / HITL承認操作
   │  ├── POST /api/jobs ──→ inngest.send("job/requested")
   │  └── GET  /api/jobs/[id]/stream ←── SSE (Realtime / Valkey)
   │
   ▼ (Event-Driven, engine-independent Zod contracts in packages/schemas)
[apps/worker (Inngest Connect WebSocket 常駐)]
   │  ├── 耐久ステップ実行 (step.run memoize で二重発火防止)
   │  ├── Step 1: services/doc へ証憑解析・チャンク化・根拠座標抽出を委譲
   │  ├── Step 2: services/api へ推論・規程RAG・決定論ゲート実行を委譲
   │  ├── Step 3: 要承認時 step.waitForEvent("job/approval.decided", timeout="7d")
   │  └── Step 4: 承認トークン単回消費・SoD検証後に外部連携コミット & 監査台帳追記
   │
   ├──→ [services/doc (FastAPI + Docling + LlamaIndex, 独立 uv.lock)]
   │       └── Upload防御 / DocumentConverter再利用 / OCR固定 / HybridChunker / Grounding
   │
   └──→ [services/api (FastAPI + Pydantic AI, 独立 uv.lock, OpenAPI/SSE SSOT)]
           └── ToolOutput構造化出力 / RAG role分離(instructions=) / 決定論ルール /
               Citation Soundness / 職務分掌(SoD) / ハッシュ連鎖監査台帳 / Taint・PII・累積ガード
```

---

## 5. Public（`agentic-doc-starter`）→ Enterprise Private 移管の境界設計

| 層 / コンポーネント             | 個人 Public（`agentic-doc-starter`）に置くもの                                                                       | Enterprise Private 移管後に追加・差し替えるもの                                       |
| :------------------------------ | :------------------------------------------------------------------------------------------------------------------- | :------------------------------------------------------------------------------------ |
| **業務ドメイン・プロンプト**    | 汎用サンプル（`SampleDocumentProposal`・合成ダミー PDF）                                                             | 経理（固定資産・仕訳）・購買（見積比較・3点突合）のスキーマ、社内規程、本番プロンプト |
| **決定論ルールエンジン**        | `DeterministicRule` 抽象＋ダミー検算ルール                                                                           | 固定資産計上基準額、消費税検算、インボイス国税庁マスタ照合、承認権限マトリクス        |
| **HITL・ガバナンス骨格**        | **職務分掌（SoD: 起票者≠承認者）・承認単回消費・改ざん検知ハッシュ連鎖監査台帳プロトコル・Taint/PII/累積ガード抽象** | 社内規定に基づく権限マトリクス（Cedar ポリシー等）、長期保管ストレージ連携            |
| **認証・テナント境界**          | `RequestContext(tenant_id, actor_id, roles)`＋アクセスガード抽象                                                     | Microsoft Entra ID (OIDC/JWT)、RBAC/ABAC、テナント別 RLS                              |
| **AI ゲートウェイ・秘密情報**   | `.env.example` と環境変数ベース切替                                                                                  | Azure Key Vault、Azure API Management / AI Foundry（Private Endpoint）                |
| **評価・SDD・セキュリティ文書** | `.sdd/security/{threat-model,reviewed-decisions}.md`、`docs/adr/`、Eval PR/Nightly 骨格                              | 匿名化済み実業務 Golden Dataset、社内セキュリティ審査証跡、シャドー運用評価           |

---

## 6. モノレポディレクトリ構成

```text
agentic-doc-starter/
├── .github/
│   ├── dependabot.yml                   # 週次最新化（Cooldown Matrix 設定＋TS6局所hold）
│   └── workflows/
│       ├── ci.yml                       # PRゲート（path filter + if: always() 集約ジョブ）
│       ├── security-daily.yml           # 日次（最低週次）SCA / uv audit / Trivy / Gitleaks / zizmor / SBOM
│       ├── codeql.yml                   # 静的セキュリティ解析（JS/TS + Python）
│       ├── dependency-review.yml        # PR 依存脆弱性・ライセンス差分遮断
│       ├── eval-pr.yml                  # PR 軽量決定論・スキーマ適合評価ゲート
│       └── prerelease-lane.yml          # 次期ランタイム先行検証（Node 27 / Python 3.15）
├── .githooks/                           # pre-commit (Biome / Ruff / Gitleaks) / pre-push
├── .gitleaks.toml / .gitleaksignore     # シークレット検知設定（※merge commit 運用）
├── .sdd/
│   ├── memory/constitution.md           # リポジトリ憲章（オリジン・型・テスト規律）
│   └── security/                        # threat-model.md / reviewed-decisions.md
├── docs/
│   ├── adr/                             # ADR（TS7+TS6隔離 / Inngest / サービス別uv.lock 等）
│   └── macos-mlx.md                     # Apple Silicon 16GB〜24GB MLX 運用ガイド
├── biome.json                           # Biome 2.6.12 統一設定
├── mise.toml                            # ツール固定＋全ポリグロットタスクの単一入口
├── package.json                         # ルート TypeScript 7.x・共通スクリプト
├── pnpm-workspace.yaml                  # TS ワークスペース（minimumReleaseAge / strictDepBuilds）
├── docker-compose.yml                   # Postgres 18(pgvector) / Valkey 9.2 / Azurite 3.38（メモリ制限付）
├── .env.example                         # 16GB〜24GB ローカル既定 ＆ 本番切替雛形
├── scripts/
│   ├── sync-contracts.sh                # OpenAPI + SSE スキーマ出力 → openapi-typescript (TS6隔離)
│   ├── forbid-model-ids.sh              # 許可リスト外のモデルIDハードコード全面禁止ゲート
│   ├── check-origin-policy.py           # 禁止オリジンモデル・禁止OCR（rapidocr等）監査
│   └── mlx-serve.sh                     # Apple Silicon 専用 uvx 隔離 MLX 起動スクリプト
├── apps/
│   ├── web/                             # Next.js 16.5 + React 19.3 + AI SDK 7 + Zod 4.6
│   │   └── src/
│   │       ├── app/                     # 証憑ビューア・HITL承認キュー・BFF / SSE Route Handlers
│   │       ├── components/agent-ui/     # ApprovalCard / StreamingStatus / ToolExecution
│   │       └── lib/                     # access-guard / approvals / audit / rate-limit / ai/registry
│   └── worker/                          # Inngest Connect 常駐ワーカー（耐久実行・日跨ぎHITL）
├── packages/
│   ├── config/                          # model-allowlist.ts (SSOT) / provider / telemetry / logger
│   ├── schemas/                         # source-only契約パッケージ（openapi-typescript + TS 6.0.3 隔離）
│   │   ├── package.json                 # zod^4.6.7, devDeps: openapi-typescript^7.13.0, typescript@6.0.3
│   │   ├── src/generated/               # openapi.snapshot.json / sse-events.schema.json / *.ts
│   │   └── tests/                       # contract-drift.spec.ts（CI 必須ゲート）
│   ├── db/                              # Drizzle スキーマ・マイグレーション・Provenance不変条件
│   └── evals/                           # PR ゲート / Tier2 / Nightly 評価ランナー骨格
└── services/
    ├── api/                             # FastAPI + Pydantic AI（独立 .python-version + uv.lock）
    │   ├── pyproject.toml               # uv_build / Ruff厳格 / Pyright strict / HF_HUB_OFFLINE=1
    │   └── app/
    │       ├── config/                  # LLM / Security / Observability / Store 設定
    │       ├── llm/factory.py           # ToolOutput 標準化・マルチLLM解決・オリジン検証
    │       ├── agents/                  # Pydantic AI + RAG role分離(instructions=) + Guardrails
    │       ├── hitl/                    # SoD(起票者≠承認者) / 単回消費 / 監査台帳ハッシュ連鎖
    │       ├── rules/                   # 決定論ルールエンジン抽象
    │       └── patterns/                # SSE 契約イベント・独自レートリミッタ（Valkey+フォールバック）
    └── doc/                             # Docling + LlamaIndex（独立 .python-version + uv.lock）
        ├── pyproject.toml               # uv_build / Ruff厳格 / Pyright strict / HF_HUB_OFFLINE=1
        └── app/
            ├── parsing.py               # DocumentConverter再利用 / OCR固定 / HybridChunker / allowed_formats
            ├── uploads.py               # ファイルサイズ・MIME・パストラバーサル防御
            ├── grounding.py             # 証憑座標(bbox/page)・Citation Soundness・Dangling遮断
            └── embeddings.py            # granite-embedding-311m-multilingual-r2 / Ollama切替
```

---

## 7. 基盤設定ファイル・契約生成スクリプト・テンプレート

### 7.1 `mise.toml`（ツール固定＋タスク単一入口）

```toml
[tools]
node = "26.15.1"
pnpm = "12.31.0"
python = "3.14"
uv = "0.14.0"

[env]
OLLAMA_NO_CLOUD = "1"
OLLAMA_HOST = "127.0.0.1:11434"
UV_MALWARE_CHECK = "1"

[tasks."contracts:gen"]
description = "Export OpenAPI & SSE schemas from FastAPI and generate TS types (isolated TS6)"
run = "bash scripts/sync-contracts.sh"

[tasks."lint:ts"]
description = "Biome check across TS/JS/JSON/CSS/MD/YAML"
run = "pnpm exec biome check ."

[tasks."lint:py"]
description = "Ruff + Pyright strict across services/api and services/doc"
run = """
uv run --directory services/api ruff check . && uv run --directory services/api pyright
uv run --directory services/doc ruff check . && uv run --directory services/doc pyright
"""

[tasks."guard:policy"]
description = "Enforce no hardcoded model IDs and US/EU/JP origin policy"
run = """
bash scripts/forbid-model-ids.sh
uv run --directory services/api python ../../scripts/check-origin-policy.py
"""

[tasks."mlx:serve"]
description = "Start isolated Apple Silicon MLX server (mlx-lm via uvx)"
run = "bash scripts/mlx-serve.sh mlx-lm"
```

### 7.2 `packages/schemas/package.json`（`ADR-0009` 二層コンパイラ・source-only 契約）

```json
{
  "name": "@starter/schemas",
  "version": "0.1.0",
  "private": true,
  "type": "module",
  "sideEffects": false,
  "exports": {
    "./*": "./src/*.ts"
  },
  "scripts": {
    "openapi:gen": "openapi-typescript ./src/generated/api-service.openapi.snapshot.json -o ./src/generated/api-service.ts",
    "typecheck": "echo '[@starter/schemas] source-only package: type-checked transitively by consumers'"
  },
  "dependencies": {
    "zod": "^4.6.7"
  },
  "devDependencies": {
    "openapi-typescript": "^7.13.0",
    "typescript": "6.0.3"
  }
}
```

### 7.3 `services/doc/pyproject.toml`（独立 `uv.lock`・Pyright `strict`・Hermetic テスト床）

```toml
[project]
name = "starter-doc-service"
version = "0.1.0"
description = "Document parsing & RAG grounding service (Docling + LlamaIndex)"
requires-python = ">=3.14,<3.15"
dependencies = [
  "docling>=2.159.2",
  "fastapi>=0.170.4",
  "httpx>=0.28.1",
  "llama-index-core>=0.14.26",
  "llama-index-embeddings-ollama>=0.10.0",
  "llama-index-node-parser-docling>=0.5.0",
  "llama-index-readers-docling>=0.5.0",
  "pydantic-settings>=2.16.0",
  "python-multipart>=0.0.20",
  "uvicorn[standard]>=0.54.0",
]

[project.optional-dependencies]
hf-local = [
  "sentence-transformers>=6.1.0",
]

[build-system]
requires = ["uv_build>=0.13.1,<0.15.0"]
build-backend = "uv_build"

[dependency-groups]
dev = [
  "pip-audit>=2.10.1",
  "pyright>=1.1.414",
  "pytest>=9.1.1",
  "pytest-asyncio>=1.4.0",
  "pytest-cov>=7.1.0",
  "pytest-env>=1.8.0",
  "ruff>=0.17.8",
]

[tool.ruff]
target-version = "py314"
line-length = 100
extend-exclude = ["*.md"]

[tool.ruff.lint]
select = ["E", "W", "F", "I", "B", "BLE", "UP", "RUF", "S", "A", "SIM", "T20", "D", "N", "C4", "C90", "TC", "PT"]
ignore = ["E501", "D105", "D107"]

[tool.ruff.lint.per-file-ignores]
"app/api/**/*.py" = ["TC001", "TC002", "TC003"]
"tests/**/*.py" = ["S101", "S105", "S106", "D"]

[tool.ruff.lint.pydocstyle]
convention = "google"

[tool.ruff.lint.mccabe]
max-complexity = 10

[tool.pyright]
pythonVersion = "3.14"
typeCheckingMode = "strict"
venvPath = "."
venv = ".venv"
include = ["app", "tests"]
reportMissingTypeStubs = false

[tool.pytest.ini_options]
asyncio_mode = "auto"
asyncio_default_fixture_loop_scope = "function"
testpaths = ["tests"]
pythonpath = ["."]
env = ["HF_HUB_OFFLINE=1"]
filterwarnings = [
  "error::DeprecationWarning",
  "ignore:This field is deprecated. Use `generate_page_images=True`:DeprecationWarning",
]

[tool.coverage.run]
source = ["app"]
branch = true
relative_files = true
```

### 7.4 `scripts/sync-contracts.sh`（OpenAPI + SSE スキーマ同期）

```bash
#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
GEN_DIR="${ROOT_DIR}/packages/schemas/src/generated"
mkdir -p "${GEN_DIR}"

echo "[1/3] Exporting OpenAPI 3.1 & SSE event schemas from services/api (SSOT)..."
uv run --directory "${ROOT_DIR}/services/api" python -m app.export_contracts \
  --openapi-out "${GEN_DIR}/api-service.openapi.snapshot.json" \
  --sse-out "${GEN_DIR}/api-service.sse-events.schema.json"

echo "[2/3] Generating TypeScript contracts via isolated TS 6.0.3 (openapi-typescript)..."
pnpm --filter @starter/schemas run openapi:gen

echo "[3/3] Formatting generated contracts & running drift test..."
pnpm exec biome format --write "${GEN_DIR}"
pnpm --filter @starter/schemas test -- contract-drift

echo "Done: OpenAPI & SSE contracts are in sync."
```

### 7.5 `.env.example`（16GB〜24GB ローカル既定 ＆ 本番切替）

```dotenv
# === Execution Environment ===
APP_ENV=local
TENANT_MODE=single_local

# === Local Hardware Profile (16gb | 24gb) ===
LOCAL_RAM_PROFILE=16gb
DOC_MAX_CONCURRENCY=1
CHAT_REQUEST_TIMEOUT=180

# === Ollama Safety Guard ===
OLLAMA_NO_CLOUD=1
OLLAMA_BASE_URL=http://127.0.0.1:11434/v1
OLLAMA_CONTEXT_LENGTH=8192

# === Logical LLM Profiles (US / EU / JP models only) ===
# Note: Local Ollama/MLX structured output MUST use ToolOutput mode (final_result).
LLM_PROFILE_FAST=ollama:granite4.2:8b
LLM_PROFILE_REASONING=ollama:granite4.2:8b
# Optional Apple Silicon MLX (stop Ollama first on 16GB RAM; launch via `mise run mlx:serve`):
# MLX_BASE_URL=http://127.0.0.1:8080/v1
# MLX_MODEL_NAME=ibm-granite/granite-4.2-8b-q4-mlx

# === Embedding Profile ===
# Mode A (Recommended: IBM HF official, 32K context, 623MB, Apache-2.0):
EMBEDDING_BACKEND=hf_local
EMBEDDING_MODEL=ibm-granite/granite-embedding-311m-multilingual-r2
CHUNK_STRATEGY=hybrid
CHUNK_MAX_TOKENS=1024
# Mode B (Ollama-only quick start; if granite-embedding:278m, keep CHUNK_MAX_TOKENS<=400):
# EMBEDDING_BACKEND=ollama
# EMBEDDING_MODEL=embeddinggemma

# === Docling OCR Engine (tesseract | ocrmac) ===
# Auto mode / RapidOCR / PaddleOCR are strictly prohibited.
DOCLING_OCR_ENGINE=tesseract
DOCLING_OCR_LANG=jpn,eng

# === Production Cloud Credentials (Uncomment in Enterprise / Staging / Prod) ===
# LLM_PROFILE_FAST=azure:gpt-5-mini
# LLM_PROFILE_REASONING=anthropic:claude-sonnet
# EMBEDDING_BACKEND=azure
# EMBEDDING_MODEL=text-embedding-3-large
# AZURE_OPENAI_ENDPOINT=
# AZURE_OPENAI_API_KEY=
# AZURE_OPENAI_API_VERSION=
# ANTHROPIC_API_KEY=

# === Local Middleware ===
DATABASE_URL=postgresql+psycopg://app:app_dev_password@127.0.0.1:5432/agentic_starter
VALKEY_URL=redis://127.0.0.1:6379/0
AZURE_STORAGE_CONNECTION_STRING=UseDevelopmentStorage=true
```

---

## 8. 継続的セキュリティ診断・依存最新化パイプライン

| 仕組み                                             | 頻度・トリガ                                         | 内容・採用ツール（欧米 OSS）                                                                                                                                                                                                           |
| :------------------------------------------------- | :--------------------------------------------------- | :------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Dependabot（`.github/dependabot.yml`）**         | **毎週月曜（セキュリティ修正は即時）**               | `npm` (`pnpm`), `uv` (`services/api`, `services/doc`), `docker`, `github-actions` を横断管理。**Cooldown Matrix**（`ADR-0012` 準拠）および `packages/schemas` の TS 6→7 hold を設定。                                                  |
| **CI ゲート（`ci.yml`）**                          | 全 PR / `main` push                                  | Biome / TypeScript 7 (`tsc`) / Ruff / Pyright `strict` / Hermetic Pytest (`HF_HUB_OFFLINE=1`) / 契約 Drift テスト / `forbid-model-ids.sh` / `check-origin-policy.py`。path filter 時は `if: always()` 集約ジョブでブランチ保護を保証。 |
| **日次／週次セキュリティ（`security-daily.yml`）** | **毎日 07:00 JST**（最低週次要件を上回る防御）＋手動 | `pnpm audit --audit-level=high`、`uv audit`、`pip-audit`、Trivy（FS/Docker）、Gitleaks、`zizmor`（GitHub Actions 監査）、Syft（CycloneDX SBOM 生成）。                                                                                 |
| **SAST・PR 依存防御**                              | PR / 週次                                            | `codeql.yml`（JS/TS + Python）、`dependency-review.yml`（新規高リスク脆弱性・非許容ライセンスの PR 遮断）。                                                                                                                            |
| **先行検証（`prerelease-lane.yml`）**              | 週次（通常 `gate` から隔離）                         | Node 27 / Python 3.15 等の次期ランタイム互換性チェック（`next-agentic-stack` / `pydantic-ai-sandbox` の Beta Lane 方式を継承）。                                                                                                       |
