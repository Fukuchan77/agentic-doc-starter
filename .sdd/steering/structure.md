# Structure

コード構成の永続メモリ。パターンと例のみで、ファイルツリーの列挙はしない。

## Organization Pattern

**プロセス境界ごとに 1 ディレクトリ**のポリグロット monorepo。TS は pnpm workspace、
Python は services ごとに独立した uv プロジェクト（相互に import しない）。
サービス間は HTTP + 契約（生成型）でのみ繋がる。

```
apps/worker/src/        # Inngest ワークフロー（耐久ステップ）
services/api/app/       # <責務>/ ごとのサブパッケージ: rules/, hitl/, llm/, models/, config/
services/api/tests/     # app/ をミラーしたテスト
```

## Directory Map (high level)

| Path | Holds |
|------|-------|
| `apps/web` | Next.js BFF（App Router: `src/app/api/...`）と最小画面 |
| `apps/worker` | Inngest ワーカー。doc → api → 承認待ち → commit のオーケストレーション |
| `services/api` | 分析（LLM + 決定論ルール）、承認判断、監査台帳。OpenAPI 契約の SSOT |
| `services/doc` | 証憑の解析・チャンク化 API（許可拡張子・サイズ上限・一時領域ステージング） |
| `packages/schemas` | 生成型（`src/generated/`）と手書き Zod ワークフロースキーマ |
| `packages/config` | モデル許可リストなど TS 共有設定 |
| `scripts/` | 契約同期、ポリシーガード、MLX 起動などの補助スクリプト |
| `specs/` | SDD 仕様（`specs/{feature}/`）。完了分は `specs/archive/` |
| `.github/workflows/` | CI、CodeQL、dependency-review、日次セキュリティ診断 |

## Naming Conventions

- TS files: kebab-case（`model-allowlist.ts`）。テストは `*.spec.ts`（`tests/` 配下）。
- TS packages: スコープ `@starter/<name>`（例: `@starter/schemas`）。
- Python: snake_case のモジュール、`test_*.py`。API パスは `/api/v1/<resource>/<action>`。
- Mise tasks: `<verb>:<target>`（`lint:ts`, `test:py`, `dev:api`, `guard:policy`）。
- 生成物は `generated/` 配下のみ。手で編集しない。

## Import / Dependency Rules

- `apps/*` は `packages/*` を import してよい。`packages/*` は `apps/*` を import しない。
- `packages/schemas/src/workflows.ts` は Inngest を import しない（エンジン非依存）。
- Python の 2 サービスは互いのコードを import しない。共有したい型は契約（OpenAPI）経由。
- worker / source-only パッケージの相対 import は `.ts` 拡張子を付ける。
- コード・テスト・コメント・docs から `specs/` や要件 ID を参照しない（トレーサビリティは spec 側から一方向）。

## Where Things Go

- 新しい API エンドポイント/モデル → `services/api/app/` の該当責務パッケージ、そして
  `mise run contracts:gen` で再生成した `packages/schemas/src/generated/` を同じ変更で commit。
- 新しい業務ルール → `services/api/app/rules/`（決定論。LLM 呼び出しに混ぜない）。
- 新しい LLM モデル → 許可リスト 3 箇所を同期して追加。ID リテラルは他所に書かない。
- 新しいワークフローのステップ → `apps/worker/src/`。入出力スキーマは `packages/schemas/src/workflows.ts`。
- 新しい mise タスク → `mise.toml`。CI の gate に入れるなら `ci` の `depends` に追加。
- テスト → 各 package / service の `tests/` に置く（Python は `app/` をミラー）。
