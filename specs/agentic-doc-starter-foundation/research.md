# agentic-doc-starter-foundation — Discovery & Research Log

`/sdd-plan` で実施した調査・判断・リスクの記録。各項目は 2026-12-30 時点の証拠に基づく。

## Discovery type

Extension（既存の骨組みを縦串で接続）+ 外部依存の追加を伴うため、Full discovery の手順（外部依存の検証、構成案の比較）を併用した。

## Investigations

### 既存コードの拡張面（Light discovery 1〜4）

- **Question**: 縦串を繋ぐにあたり、どこがスタブで、どの既存パターンを再利用できるか。
- **Findings**:
  - Worker の全ステップがスタブ。`parse-document` は固定文字列、`analyze-document` は常に `requiresHitl: true`、commit は何もしない（`apps/worker/src/inngest.ts:22-56`）。`start.ts` は Inngest に接続しない placeholder（`apps/worker/src/start.ts:6-11`）。
  - Web BFF の `POST /api/jobs` は JSON の `JobRequestedEventSchema` を検証して 202 を返すだけで、ファイル受信・Blob 保存・イベント発行がない（`apps/web/src/app/api/jobs/route.ts:10-24`）。承認・状態照会の route と画面は存在しない。
  - Agent API の analyze はヒューリスティック（固定の confidence 0.50/0.88/0.95）で LLM を呼ばない（`services/api/app/main.py:45-91`）。`build_tool_output_agent` は定義のみで未使用（`services/api/app/llm/factory.py:46-59`）。
  - `/api/v1/approvals/decide` は `requester_id` / `approver_id` をリクエスト本文から受け取る（`services/api/app/models/contracts.py:73-84`）。要件 5.5 に反するため契約変更が必要。トークンは「消費済みか」だけを見ており、ジョブ・テナントへの紐付けがない（`services/api/app/hitl/ledger.py:61-67`）。
  - 台帳はモジュールグローバルの `_ledger`（`services/api/app/main.py:19`）。`create_app()` ごとに分離されず、テスト間で状態を共有する。Repository 抽象がない。整合性検証もない。ロックがなく、同時追記で連鎖が分岐し得る（要件 6.6、7.6）。
  - Document Service はチャンクの `node_id` と本文のみ返し、証憑座標（ページ・bbox・抜粋）を返さない（`services/doc/app/main.py:24-41`）。内容形式（マジックバイト）検査、同時実行上限、`granite-embedding:278m` のトークン上限検査がない。`get_parser` のシングルトンは `global` 変数（`services/doc/app/main.py:44-54`）。
  - 422 の `detail` に Docling の例外文字列を含める（`services/doc/app/main.py:98-102`）。要件 3.6（内部パスを含めない）に反する可能性がある。
  - SSE 契約に `failed` イベントがない（Python 側 `contracts.py:98-135` は 3 種、Zod 側 `workflows.ts:44-69` は 4 種）。要件 8.9 の不一致。
  - 契約ずれテストはスナップショットがなければ成功扱いで抜ける（`packages/schemas/tests/contract-drift.spec.ts:28-30`）。要件 8.5 に反する。`src/generated/` は `.gitkeep` のみ。
  - `.gitignore:21` の `lib/`（Python テンプレート由来）が `apps/web/src/lib/` を無視している（`git check-ignore` で確認）。このままでは `apps/web/src/lib/**` がコミットされない。
  - CI の Action はタグ固定（`actions/checkout@v4` 等）で、`aquasecurity/trivy-action@master` はブランチ参照（`.github/workflows/security-daily.yml:48`）。要件 12.9 に反する。`ci-gate` はスキップを失敗扱いにするが結合テストのジョブがない。
  - セキュリティ日次に zizmor（Actions 監査）、SBOM、`uv audit` がない。prerelease-lane（Node 27 / Python 3.15）ワークフローがない。
  - `LOCAL_RAM_PROFILE` / `DOC_MAX_CONCURRENCY` / `OLLAMA_CONTEXT_LENGTH` は `.env.example` にあるが、どの Settings も読んでいない（`services/api/app/config/settings.py:29-43`、`services/doc/app/config.py:21-36`）。
  - `.env.example` の `EMBEDDING_MODEL` は `ibm-granite/...` だが TS 側は `hf_local:ibm-granite/...` と接頭辞付き（`packages/config/src/model-allowlist.ts:26-33`）。TS 側にだけ `azure:text-embedding-3-large`、`cohere:embed-v4` がある。要件 9.7 の同一性を比べるには正規化規則が必要。
- **Evidence**: 上記 file:line。`git check-ignore -v apps/web/src/lib/ai/registry.ts` → `.gitignore:21:lib/`。

### 回帰ベースライン（既存テスト）

- **Question**: 拡張対象を既に検査しているテストはどれか。
- **Findings**: `services/api/tests/test_api.py`（算術不一致で block、SoD 403、トークン再利用 409。ただし本文の requester/approver に依存しており契約変更で書き換えが必要）、`services/doc/tests/test_doc_service.py`（415、フェイクパーサで 200）、`packages/config/tests/model-allowlist.spec.ts`、`packages/schemas/tests/contract-drift.spec.ts`。Worker と Web にテストはない（`--passWithNoTests`）。
- **Evidence**: 各テストファイル。

### Inngest のバージョンとテスト用エンジン（Open Question 7）

- **Question**: Inngest のテスト用エンジンを現行の v3 で使えるか。v4 へ上げるべきか。
- **Findings**:
  - リポジトリは `inngest@3.54.2`（`pnpm-lock.yaml:1827`）。npm の `latest` は `4.28.1`（2026-12-18 公開）、v3 は `v3-lts` タグ（3.54.0）で保守のみ。
  - `@inngest/test@1.0.0`（2026-03-25）は `peerDependencies: inngest ^4.0.0`。v3 で使えるのは `0.1.9`（2025-11-03、`dependencies: inngest ^3.42.3`）。
  - v4 では `createFunction({ id, triggers: { event } }, handler)` の 2 引数形式で、トリガーは第 1 引数に入る。v3 形式（3 引数）はエラーになる。型付きイベントは `eventType(name, { schema })` で Zod（StandardSchema）を受ける。スキーマの変換（transform/default）は使えない。
  - テスト用エンジンは `t.execute({ steps: [{ id, handler }] })` でステップを差し替える。`step.waitForEvent` も ID で差し替え、`null` を返せば期限切れを再現できる。`transformCtx` と `mockCtx` で ctx を差し替える。
  - テスト用エンジンの既知の制限: 再試行を再現しない（1 回の失敗で確定）、`onFailure` を自動実行しない、ステップ出力の JSON 往復を再現しない、関数内の `inngest.send()` を自動モックしない。
  - `NonRetriableError` を投げると再試行せずに失敗が確定する。イベントの `id` を指定すると同じ ID の再送で関数が再実行されない（重複排除）。
- **Decision**: v4（`inngest@4.28.1`）へ上げ、`@inngest/test@1.0.0` を使う。Worker は全面的に書き直すので移行の追加コストは小さく、憲章 8（最新安定版）にも合う。再試行と `onFailure` はテスト用エンジンで再現できないため、失敗確定時の処理を純関数に切り出して単体テストする。
- **Evidence**: `pnpm view inngest dist-tags`、`pnpm view @inngest/test@1.0.0 peerDependencies`、`pnpm view @inngest/test@0.1.9 dependencies`、Context7 `/inngest/inngest-js`（`packages/test/README.md`、`components/triggers/triggers.ts`、`components/Inngest.ts`、`components/NonRetriableError.ts`、`types.ts` の `id`）。

### Inngest Dev Server の起動方法

- **Question**: 手動実行用テストとローカル通し動作で、Inngest Dev Server をどう起動するか。
- **Findings**: 公式イメージ `inngest/inngest`（`v1.60.0`、2026-12-24）を `inngest dev` で起動し、8288（API/UI）と 8289（`connect()` 用）を公開する。SDK は `INNGEST_DEV=1` で Dev Server を使い、`INNGEST_BASE_URL` で接続先を指定する。npm の `inngest-cli` は `postinstall` を持ち、`strictDepBuilds` の明示許可が要る。mise のレジストリに inngest はない。
- **Decision**: docker compose に `inngest` サービスを追加する（`127.0.0.1` バインド、`mem_limit: 256m`）。既存の合計 1344 MiB（768 + 256 + 320）に足すと上限 1.35 GB を超えるため、本 spec で未使用の Postgres を 512 MiB に下げる（512 + 256 + 320 + 256 = 1344 MiB）。
- **Evidence**: Docker Hub tags API、Context7 `/websites/inngest`（Docker-based local development）、`docker-compose.yml:10,26,42`。

### Docling の証憑座標（ページ・bbox）

- **Question**: Document Service が各チャンクの証憑座標を返すには、どのデータを使うか。
- **Findings**:
  - `DoclingNodeParser` はチャンクの `meta.export_json_dict()` を `node.metadata` に入れる。ここに `doc_items[].prov[]`（`page_no`、`bbox{l,t,r,b,coord_origin}`、`charspan`）が含まれる。ページ寸法は含まれない。
  - ページ寸法は `DoclingDocument.pages[page_no].size{width,height}` にある。`DoclingReader(export_type=JSON)` の出力本文は DoclingDocument の JSON なので、そこから寸法を得られる。
  - `BoundingBox.to_top_left_origin(page_height)` で左上原点に揃え、幅・高さで割れば 0〜1 に正規化できる（docling-core の DocLang 変換も同じ計算）。
  - バックエンドごとに provenance の有無が異なる。PDF・PPTX・XLSX は `ProvenanceItem` を作るが、DOCX（`msword_backend.py`、`docx/`）と CSV（`csv_backend.py`）は作らない（grep で 0 件）。HTML はコード上は作るが、`render_page`（既定 False、ヘッドレスブラウザで描画）を有効にしたときだけで、標準設定では `prov` もページ寸法も空になる（2026-12-31 に実際に変換して確認）。
  - XLSX の座標はセル番号が単位で、連続した表ごとに 1 つの範囲になる。ページはシート、ページ寸法は A1 から最終セルまでの列数・行数（2 表のシートで `(0,0,3,3)` と `(5,7,7,10)`、寸法 `(7,10)`。2026-12-31 に確認）。PPTX は図形ごとの範囲を返す。
- **Decision（2026-12-30 の plan 検証と 2026-12-31 の tasks 検証で改訂）**: DOCX・CSV・HTML は許可形式から外す（要件 1.1・3.2 を改訂）。`grounding.py` は `doc_items[].prov[]` とページ寸法から正規化 bbox を作る。座標を持たない項目では架空の座標を作らない。
- **Decision（当初案、廃止）**: 座標を持たない形式では架空の座標を作らず、証憑座標 0 件として返す（Worker が `EVIDENCE_UNAVAILABLE` で終了する）。DOCX・CSV が縦串を通らないことを既知の制限として明記する。
- **Evidence**: `services/doc/.venv/.../llama_index/node_parser/docling/base.py`（`metadata = chunk.meta.export_json_dict()`）、Context7 `/docling-project/docling-core`（`ProvenanceItem`、`PageItem`、`BoundingBox.to_top_left_origin`、`DocMeta.doc_items`）、`grep -c "ProvenanceItem\|prov=" docling/backend/*.py`。

### Pydantic AI のテスト用モデルとタイムアウト

- **Question**: analyze の LLM 呼び出しを CI で hermetic に検証し、タイムアウトと出力不正を再現できるか。
- **Findings**: `FunctionModel(function)` は受け取ったメッセージに応じて任意の `ModelResponse`（`ToolCallPart` を含む）を返せる。`TestModel` は固定の出力引数を返せる。`Agent.override(model=...)` で差し替え、`models.ALLOW_MODEL_REQUESTS = False` で実モデルへの要求をテストで失敗させられる。`ModelSettings['timeout']` は OpenAI 系モデルにのみ転送され、他のモデルでは無視される（警告）。インストール済みは `pydantic-ai-slim 2.85.0`。
- **Decision**: タイムアウトは `ModelSettings` に頼らず `anyio.fail_after(CHAT_REQUEST_TIMEOUT)` で呼び出し全体を囲む。分析器は DI で差し替え、テストは `FunctionModel` を使う。`conftest.py` で `ALLOW_MODEL_REQUESTS = False` を設定する。
- **Evidence**: Context7 `/pydantic/pydantic-ai`（`docs/api/models/function.md`、`docs/production.md`、`docs/timeouts.md`）、`services/api/uv.lock:873-874`。

### Next.js 16 のアップロードと CSP

- **Question**: 20 MiB のアップロード受信と CSP 付与で、Next.js 16 の制約はあるか。
- **Findings**: `proxy.ts` が動くリクエストは本文がメモリに複製され、`proxyClientMaxBodySize`（既定 10 MB）を超えると黙って切り詰められる。公式ドキュメントは、アップロードを受ける経路を `matcher` で除外し、認証などは route 自体で行うよう勧める。CSP は `proxy.ts` で毎リクエストの nonce を作って付与する方式が公式例。
- **Decision**: `proxy.ts` はページにのみ適用し（`matcher` で `/api` を除外）、nonce 付き CSP を付ける。`/api/**` には `next.config.ts` の `headers()` で `Content-Security-Policy: default-src 'none'; frame-ancestors 'none'` と `no-store` を付ける。アップロード route は `Content-Length` を先に検査してから `formData()` を読む。
- **Evidence**: Context7 `/vercel/next.js`（`docs/01-app/02-guides/content-security-policy.mdx`、`backend-for-frontend.mdx`、`proxyClientMaxBodySize.mdx`）。

### サービス結合テストの構成（要件 14.1、14.2）

- **Question**: Worker（TypeScript）と 2 つの FastAPI サービス（Python、別 venv）を「同一プロセス内の ASGI クライアント」で繋げるか。
- **Findings**: TypeScript のテストから Python の ASGI アプリを同一プロセスで呼ぶ手段はない。2 つの Python サービスは venv と `uv.lock` が別で、憲章 4 により互いを import できないため、Python 側で 1 プロセスにまとめることもできない。Docling の PDF パイプラインはレイアウトモデルの重みを要し、`HF_HUB_OFFLINE=1` の CI では動かない。`pypdfium2 5.16.1` は Document Service の `uv.lock` に推移的依存として既にあり、ML モデルなしで PDF の文字と文字位置を取り出せる。
- **Options**:
  - A. Vitest から 2 つの FastAPI アプリを uvicorn の子プロセスとして `127.0.0.1` の空きポートで起動し、Worker を `@inngest/test` で実行する。Python 側はテスト専用のアプリファクトリでフェイクモデルとテスト用パーサを注入する。
  - B. Python 側で Worker のロジックを再実装して ASGI クライアントで繋ぐ。Worker の実コードを通らないので縦串の証明にならない。
  - C. Unix ドメインソケットで繋ぐ。TCP は使わないが、Node 側に `undici` の追加依存が要り、得るものが少ない。
- **Decision**: A を採る。外部ネットワーク・Docker・実モデルは使わないが、ループバック TCP と子プロセスを使うので、要件 14.1 をこの構成に合わせて改訂した（2026-12-31）。
- **Evidence**: `services/doc/uv.lock:2192-2193`、憲章 4、`services/doc/pyproject.toml:79`。

### 補助ライブラリ（内容形式判定）

- **Question**: 要件 3.3（内容から判定した形式と拡張子の一致）に何を使うか。
- **Findings**: `filetype 1.2.0` は Document Service の `uv.lock` に推移的依存として既にあるが、OOXML の判定は ZIP のエントリの並び順と読み込む先頭の範囲（約 8 KB）に依存する。2026-12-31 の確認では、エントリを並べ替えた PPTX（Docling は正常に変換できた）と、先頭側に大きなエントリを置いた PPTX・XLSX が、ただの ZIP と判定された。
- **Decision（2026-12-31 改訂）**: `filetype` は使わず、依存を追加しない。PDF は先頭の `%PDF-` を確認する。PPTX・XLSX は標準ライブラリの `zipfile` でエントリ名の一覧を読み、`[Content_Types].xml` と本体（`ppt/presentation.xml` / `xl/workbook.xml`）の両方があることを確認して、改名した DOCX や単なる ZIP を拒否する。本体を別の名前で出力するツールのファイルは拒否される（`python-pptx`・`openpyxl` の出力はこの名前を使う。Office 製品が保存した実ファイルでは未確認）。
- **Evidence**: `services/doc/uv.lock:696-697`。

### Python 依存の脆弱性監査

- **Question**: 要件 13.3 の「uv」監査は何で行うか。
- **Findings**: `uv 0.14.0` に `uv audit` サブコマンドがあり、既知の脆弱性と非推奨・隔離状態を監査する。ネットワークが要る。
- **Decision**: 日次セキュリティで `uv audit` と `pip-audit` を両方実行する。
- **Evidence**: `uv help audit`。

## Existing patterns to reuse

| Pattern | Location | Why reuse |
|---------|----------|-----------|
| `create_app()` ファクトリ + `Depends` による DI | `services/api/app/main.py:27`, `services/doc/app/main.py:57` | テストで `dependency_overrides` による差し替えが既に使われている |
| `DocumentParser` Protocol（DI の継ぎ目） | `services/doc/app/parsing.py:49-54` | ML モデルなしの hermetic テストを可能にする既存の境界 |
| Settings の `field_validator` による許可リスト拒否 | `services/api/app/config/settings.py:45-52` | 起動時拒否（9.2、3.8、11.5）を同じ方式で追加する |
| `MoneyStr`（Decimal を JSON で文字列化） | `services/api/app/models/contracts.py:13-16` | 10 進文字列の金額を全契約で統一 |
| frozen Pydantic モデル | `services/api/app/models/contracts.py` 全体 | 契約モデルの不変性 |
| `ToolOutput(name="final_result")` | `services/api/app/llm/factory.py:57` | ローカルモデルで必須の構造化出力方式 |
| エンジン非依存 Zod スキーマ | `packages/schemas/src/workflows.ts` | Worker・Web の入出力型の正本 |
| 決定的 JSON 出力（`sort_keys`, `indent=2`） | `services/api/app/export_contracts.py:21-29` | 契約スナップショットの決定性（8.2） |
| `if: always()` 集約ゲートジョブ | `.github/workflows/ci.yml:64-79` | 必須ジョブ追加時に同じ方式で拡張 |

## External dependencies

追加・更新する依存のみ。既存の依存は変更しない。

| Dependency | Version | Purpose | License | Install scripts | Direct deps | Publisher / repository | Verified |
|------------|---------|---------|---------|-----------------|-------------|------------------------|----------|
| `inngest`（apps/worker、apps/web） | 3.54.2 → 4.28.1 | 耐久ワークフロー、Web からのイベント発行 | Apache-2.0 | なし | 23 | Inngest Inc.（米国）/ `github.com/inngest/inngest-js` | npm `latest`、2026-12-18 公開（`minimumReleaseAge` 4320 分を満たす） |
| `@inngest/test`（tests/integration、apps/worker dev） | 1.0.0 | Inngest のテスト用エンジン | Apache-2.0 | なし | 2 | Inngest Inc.（米国）/ `github.com/inngest/inngest-js` | npm、peer `inngest ^4.0.0`、2026-03-25 公開 |
| `@azure/storage-blob`（packages/service-clients。apps/web・apps/worker はこのパッケージ経由で使う） | 12.34.0 | Azurite / Azure Blob への保存・取得 | MIT | なし | 15 | Microsoft（米国）/ `github.com/Azure/azure-sdk-for-js` | npm、2026-09-24 公開 |
| `@playwright/test`（apps/web dev） | 1.66.1 | 手動実行用ブラウザ E2E | Apache-2.0 | なし（ブラウザ本体は `playwright install` で明示取得） | 1 | Microsoft（米国）/ `github.com/microsoft/playwright` | npm、2026-12-17 公開 |
| `@vitest/coverage-v8`（ルート dev） | 5.1.2 | TS のブランチカバレッジ（vitest 5.1.2 と一致） | MIT | なし | 10 | Vitest チーム（OSS）/ `github.com/vitest-dev/vitest` | npm |
| `pypdfium2`（services/doc dev） | 5.16.1（推移的依存を dev に明示） | 結合テスト用の軽量 PDF パーサ | BSD-3-Clause / Apache-2.0（同梱 PDFium は BSD-3-Clause） | —（ビルド済み wheel。PDFium バイナリを同梱） | 0 | pypdfium2-team / `github.com/pypdfium2-team/pypdfium2`（PDFium は Google、米国） | `services/doc/uv.lock:2192`、`.venv` の METADATA |
| `python-pptx`（services/doc dev） | 1.0.2（推移的依存を dev に明示） | テスト用 PPTX の生成 | MIT | —（純 Python wheel） | 4 | `github.com/scanny/python-pptx`（OSS） | `services/doc/uv.lock:2307`、`.venv` の METADATA |
| `openpyxl`（services/doc dev） | 3.1.5（推移的依存を dev に明示） | テスト用 XLSX の生成 | MIT | —（純 Python wheel） | 1 | `foss.heptapod.net/openpyxl/openpyxl`（OSS） | `services/doc/uv.lock:1790`、`.venv` の METADATA |
| `pyyaml`（services/api dev） | 6.0.5（推移的依存を dev に明示） | ワークフロー定義の構造テスト | MIT | —（対象環境はビルド済み wheel。sdist はビルドスクリプトを実行する） | 0 | yaml.org の `github.com/yaml/pyyaml`。作者 Kirill Simonov（プロフィール上はシカゴ）、PyPI の所有者は ingy・nitzmahone・tinita（tinita はベルリン） | `services/api/uv.lock`、PyPI 6.0.5 のメタデータ（2026-12-31） |
| `opencv-python-headless`（services/doc） | 5.1.0.95（`rapidocr` 経由だった推移的依存を直接依存へ） | Docling の表構造解析が `cv2` を使う | Apache-2.0（同梱 FFmpeg は LGPL-2.1） | —（ビルド済み wheel） | 1（`numpy`） | `github.com/opencv/opencv-python`。本体の開発元は下の「OpenCV の開発元」 | `services/doc/uv.lock`、METADATA、下の出典（2026-12-31） |
| `inngest/inngest` イメージ（docker compose） | v1.60.0 | ローカル Dev Server（`127.0.0.1` のみ、非公開運用） | SSPL-1.0（Inngest Inc.、2022。3 年後に Apache-2.0 へ移行）。未改変の実行はローカル開発で許可されるが、第三者へのサービス提供は SSPL 第 13 条の対象 | — | — | Inngest Inc.（米国）/ Docker Hub 公式 | Docker Hub、2026-12-24。ライセンスは `github.com/inngest/inngest` LICENSE で確認（2026-12-30）。固定するのは digest（`v1.60.0` のタグを digest に固定して記録する） |

npm の 5 件は `pnpm view <pkg>@<ver> license repository.url scripts` で確認した（2026-12-30）。preinstall・install・postinstall はいずれも定義がなく、`strictDepBuilds` の許可追加は要らない。Direct deps は `pnpm view <pkg>@<ver> dependencies` の件数。Dev Server イメージのライセンスは実装時に確認し、問題があれば reviewed-decisions に記録する。

lock に新しく増える Python パッケージはない（`pyyaml`・`opencv-python-headless` を含む表の Python 依存は、いずれも以前から lock にある）。`anyio` は FastAPI の依存として既存、`hashlib`・`secrets`・`hmac` は標準ライブラリ。

### OpenCV の開発元（使用を承認、ADR-0011）

2026-12-31 に公開情報で確認した。開発者ごとの所在地や貢献の割合は確認していない。

- 運営は非営利の Open Source Vision Foundation（<https://opencv.org/about/>）。代表は Gary Bradski、CEO は Satya Mallick（<https://opencv.org/leadership/>）。
- 現在の中核の貢献組織は Big Vision、Xperience AI、中国・深圳の研究機関 AIRS が支える OpenCV China チーム（<https://github.com/opencv/opencv/wiki/Contributors>）。
- OpenCV 5 の発表は Big Vision、OpenCV China（RISC-V・組み込み対応を主に担当）、OpenCV.ai を開発側として挙げる（<https://opencv.org/opencv-5/>）。OpenCV.ai の所在地は確認していない。
- 沿革: 開発チームは Intel 内で始まり、Itseez を経て 2016 年に Intel に戻った。2019 年以降の中核は Intel、OpenCV China、xperience.ai に分かれた（<https://opencv.org/anniversary/>）。Intel ロシアの技術者も主要な貢献者だった（<https://en.wikipedia.org/wiki/OpenCV>）。

**Decision（2026-12-31、利用者が承認）**: OpenCV の使用を認める。理由・影響範囲・見直し条件は `docs/adr/0011-opencv-origin-exception.md` に記録する。

## Architecture decisions

ここに挙げた判断は、実装時に `docs/adr/` へ ADR として記録する（plan.md の File Structure Plan 参照）。

### ADR-A: ジョブ状態・承認トークン・冪等キーを Agent API の InMemory リポジトリに置く（Open Question 1）

- **Context**: Web BFF が状態照会し、Agent API が起票者と承認トークンを判定し、Worker が状態を更新する。永続化は次 spec。
- **Decision**: Agent API に `JobRepository`（ジョブ状態、起票者、提案、トークンのハッシュ、冪等キー、commit 記録）と `AuditLedgerRepository` を置き、どちらも InMemory 実装とする。Web BFF と Worker は Agent API の HTTP 契約越しにのみ読み書きする。
- **Alternatives**: Valkey に置く（Redis クライアント依存が増え、永続化 spec と二重作業になる）。Web BFF に置く（Next.js のプロセスに状態を持たせると Worker から更新できない）。
- **Consequences**: Agent API の再起動でジョブ状態・トークン・台帳がすべて消える。Worker の状態更新は 404 になり、ジョブは `failed` へ倒れる。既知の制限として文書化する。

### ADR-B: 金額は起票者が投入時に申告し、LLM は分類・要約・信頼度のみ返す

- **Context**: `AnalyzeDocumentRequest` は金額 3 種を必須とし（要件 4.9）、要件 4.3 は LLM から得る項目を分類・要約・信頼度に限る。現状、金額の出所がない。
- **Decision**: 起票画面で小計・税額・合計（10 進文字列）を入力させ、`job/requested` イベントで analyze まで運ぶ。決定論チェックはこの申告値に対して行う。
- **Alternatives**: LLM に金額を抽出させる（決定論ゲートの入力が LLM 出力になり、憲章 2 の趣旨に反する）。正規表現で本文から抽出する（業務ドメイン依存のロジックになり、憲章 9 に反する）。
- **Consequences**: 申告値と証憑本文の照合は本 spec では行わない。業務ルールとして移管後に追加する。照合がないため合計額を承認省略の条件にせず、承認画面で申告金額と証憑の抜粋を並べて承認者が確認する。

### ADR-C: 信頼度は LLM の自己申告値を使い、決定論ゲートが上位に立つ（Open Question 5）

- **Context**: LLM の信頼度を何に使うか。指示に従うモデルは信頼度を自由に上げられる。
- **Decision**: LLM の構造化出力の `confidence` を使い、承認者への参考表示にだけ使う。承認はすべてのジョブで必須とし、`block` があれば分類を `manual_review` にする。
- **Alternatives**: 決定論要素との合成（例: 本文中に申告合計額が現れなければ上限を下げる）。根拠を持つ規則が業務依存になるため見送る。
- **Update（2026-12-31、レビュー反映）**: 当初は信頼度と合計額の上限で承認を省く案（要件 4.8・4.12 の 2026-12-30 版）を採ったが廃止した。上限未満では指示文で承認を省かせる余地が残り、合計額は申告値なので高額の文書でも過少申告で上限を下回れる。
- **Consequences**: 低額のジョブも承認が要る。自動承認は、申告値と証憑の照合ルールができてから次 spec 以降で検討する。

### ADR-D: 認可入力は RequestContext、開発ではヘッダー注入のスタブ、Worker は `workflow` ロールを併せ持つ

- **Context**: 要件 5.x。Worker が analyze・状態更新・台帳確認を行うには、起票者・承認者とは別の権限が要る。
- **Decision**: ロールは `requester`・`approver`・`workflow` の 3 種。analyze（提案のジョブへの結び付けとトークン発行）、状態更新、commit は `workflow` を要する。Worker は起票者の `tenant_id`・`actor_id` に `workflow` ロールを付けた RequestContext を伝播する。開発用スタブは `x-dev-tenant-id`・`x-dev-actor-id`・`x-dev-roles` ヘッダーを読む。
- **Alternatives**: analyze を `requester` で呼ぶ（起票者がブラウザから analyze を直接呼び、Worker より先に偽の提案を結び付けられる）。
- **Consequences**: スタブは任意のロールを名乗れるため `APP_ENV=local` 限定とし、それ以外で本番ガード未構成なら起動を拒否する。

### ADR-E: 承認トークンは承認待ち一覧で承認者に渡す（Open Question 2）

- **Decision**: `GET /api/v1/approvals/pending` が `approver` ロールの利用者に、自テナントの承認待ちジョブとトークンを返す。画面はトークンを判断フォームの hidden 値に持つ。一覧で返すため Agent API はトークンの平文を `JobRepository` のメモリ内にだけ保持し（台帳・ログ・他の応答には出さない）、`hmac.compare_digest` で照合する。Worker と Inngest のイベントにはトークンを載せない。
- **Consequences**: トークンは承認者のブラウザに届く。単回消費と SoD はサーバー側で強制されるため、値が漏れても二重承認・自己承認はできない。脅威モデルに記録する。

### ADR-F: 結合テストはループバックの子プロセスで繋ぐ

- 上記「サービス結合テストの構成」の選択肢 A。要件 14.1 はこの構成に合わせて改訂済み（2026-12-31）。

### ADR-G: Inngest v4 へ移行し、Dev Server を docker compose に置く

- 上記「Inngest のバージョン」「Dev Server の起動方法」。Postgres の `mem_limit` を 512 MiB に下げる。

### ADR-H: Taint/PII/累積ガード抽象は本 spec に含めない（Open Question 6）

- **Decision**: 本 spec は縦串とガバナンスゲートに絞る。指示文の扱いは「証憑本文をデータとして渡す」「決定論ゲートが上位」で担保し、Taint/PII ガードは移管境界の文書と脅威モデルに未対応として記録する。

### ADR-I: `forbid-model-ids` の検出範囲を広げる（Open Question 4）

- **Decision**: `.ts`/`.tsx`/`.mts`/`.py` で二重引用符・単一引用符・バッククォートの文字列リテラルを対象にし、`.json`/`.yaml`/`.yml`/`.toml` の値も対象にする。ロックファイル、生成物、許可リスト正本、テストは除外し、除外理由をスクリプトに書く。
- **改訂（2026-12-31、Wave 2 レビュー後）**: 引用符・代入形式・コメントを正規表現で見分ける方式をやめ、対象範囲の全ファイル・全行を名前で照合する。コメントの除外も廃止する。5 回のレビューで見つかった見逃しの多くが、言語の構文を正規表現で判定する部分と、除外パターンが行の内容にも一致する点から生じていた。名前の一覧は開いた集合なので、照合だけでは完全にならない。許可外のモデルを止める役割は、モデル SDK の import 制限と構築直前の許可リスト照合に持たせる。

## Risks & open questions

- ✅ 要件 4.8 の保証範囲 — 決定済み（2026-12-31）: 承認はすべてのジョブで必須なので、指示文は HITL 判定を変えない。指示に従うフェイクモデルで検証し、実モデルでの挙動（分類・要約への影響）は手動実行用テスト（Ollama/MLX）で確認する。
- ✅ DOCX・CSV・HTML は Docling が標準設定で座標を出さない — 決定済み（DOCX・CSV は 2026-12-30、HTML は 2026-12-31）: 許可形式から外し、投入時に 415 とする。座標の推定は次 spec。
- ✅ 承認イベントの取りこぼし — 決定済み（2026-12-30、plan 検証）: 二段構えの待機をやめ、1 時間ごとの周回で台帳を確認する。検知遅延の上限は 1 時間。
- ⚠️ Docling の実パイプライン（レイアウトモデル）は CI で動かない — mitigation: CI はテスト用の pypdfium2 パーサで縦串を検証し、実 Docling はブラウザ E2E（手動実行用）で通す。
- ⚠️ Inngest v4 への移行で、`connect()` の import 先・型付きイベントの API が想定と違う可能性 — mitigation: 実装の最初のタスクで Context7 と型定義を確認し、違えば plan.md を改訂する。
- ⚠️ ステップ出力のサイズ — parse ステップは最大 200,000 文字と座標を返す。Inngest のステップ出力上限に近づく可能性がある。mitigation: 座標は analyze に渡す件数（50 件）に絞ってから返す。
- ⚠️ `scripts/mlx-serve.sh` の vllm-mlx 既定ツールパーサ名 `qwen3_coder` — モデルではなく出力形式名だが、オリジン方針の検査語を含む。mitigation: granite 用パーサが使えるか実装時に確認し、使えるなら既定を変える。使えなければ reviewed-decisions に記録する。
- ⚠️ ブランチ保護（要件 12.10）はリポジトリ設定で、コードからは強制できない — mitigation: 設定手順と確認コマンドを文書化し、人の確認項目とする。
- ✅ ジョブ状態を InMemory に置き、再起動で照会できなくなる制限を受け入れる（Open Question 1）— 決定済み（2026-12-30、推奨案を採用）。`docs/known-limitations.md` に明記する。
- ✅ 結合テストのループバック構成（ADR-F） — 決定済み（要件 14.1 を改訂、2026-12-31）。
- ✅ 金額を起票者の申告とする（ADR-B）。起票画面に金額入力欄を置く — 決定済み（2026-12-30、推奨案を採用）。
- ✅ チャット用許可リストの比較を TS と Agent API の 2 か所、Embedding 用を TS と Document Service の 2 か所とする — 決定済み（要件 9.6 を改訂、2026-12-31）。
