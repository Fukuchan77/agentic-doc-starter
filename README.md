# agentic-doc-starter

Polyglot Agentic AI スターターモノレポです（Next.js 16 + Inngest v4 Worker + FastAPI / Pydantic AI + Docling）。

## サービス構成

- `apps/web` (Next.js 16) — BFF および起票・状態・承認待ち一覧画面
- `apps/worker` (Inngest v4) — 永続ワークフロー（parse → analyze → 承認待ち周回 → commit）
- `services/doc` (FastAPI + Docling) — 証憑解析・証憑座標（bbox）抽出
- `services/api` (FastAPI + Pydantic AI) — 決定論ルール・LLM 分析提案・ハッシュ連鎖監査台帳
- `inngest` (docker compose) — ローカル開発用 Inngest Dev Server（`127.0.0.1:8288`）

## セットアップ

```bash
cp .env.example .env
mise run setup
mise run dev:infra
```

Linux / WSL2 でも同じ手順で起動できます。ただし MLX（Apple Silicon 専用）は対象外のため、ローカル LLM には Ollama を使用してください。

## 主なタスク

- `mise run gate` — 全体品質ゲート（lint・型検査・単体/結合テスト・ポリシー検査・契約差分）
- `mise run dev:api` / `dev:doc` / `dev:web` / `dev:worker` — 各サービスの起動
- `mise run contracts:gen` — OpenAPI/SSE 契約と TypeScript 型の再生成
- `mise run test:manual:ollama` / `test:manual:mlx` / `test:manual:e2e` / `test:manual:nfr` — 手動実行テスト

## ローカル LLM の切替

- `.env` の `LLM_PROFILE_FAST` / `LLM_PROFILE_REASONING`（`provider:model` 形式）で Ollama と MLX、クラウドを切り替えます。
- `LOCAL_RAM_PROFILE=16gb` では Ollama と MLX を排他利用してください（詳細は [docs/macos-mlx.md](docs/macos-mlx.md)）。

## ドキュメント

- [既知の制限](docs/known-limitations.md)
- [コントリビューションガイド](CONTRIBUTING.md)
- [エンタープライズ移管ガイド](docs/enterprise-migration.md)
- [macOS MLX 運用ガイド](docs/macos-mlx.md)
