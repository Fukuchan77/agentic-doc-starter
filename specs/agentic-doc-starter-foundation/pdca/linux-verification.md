# Linux での検証結果（2027-01-01）

対象は `main` の 8a4b46e。17.2 で `NOT_RUN` だった Linux の確認である。**一部は代替を使っているため、Linux で全機能が動くことの確認は完了していない**（要件の Portability）。

## 環境

- クラウド上の Linux コンテナ: Ubuntu 24.04.5 LTS、カーネル 6.18.44、x86_64、4 CPU、メモリ 15 GiB、GPU なし。WSL2 と実機の Linux では確認していない
- Docker 29.10.2、Docker Compose 5.8.1、Tesseract（jpn、eng）、Ollama 0.40.26
- モデル: `ollama:granite4.2:3b`（`.env.example` の既定は 8b。CPU だけのため 3b にした）

## 手順

README の `cp .env.example .env` → `mise run setup` → `mise run dev:infra` → `dev:api` / `dev:doc` / `dev:web` / `dev:worker` を実行した。この環境の制約で、次の変更が必要だった。

- `api.osv.dev` に接続できないため、`mise.local.toml` で `UV_MALWARE_CHECK=0` にした
- mise のレジストリに接続できないため、Node 26.15.1、pnpm 12.31.0、uv 0.14.0 は PATH のものを使った
- Playwright のブラウザを取得できないため、導入済みの Chromium（revision 1243）を使った

## 結果

| 項目 | 結果 | 内容 |
|---|---|---|
| `mise run dev:infra`（Postgres、Valkey、Azurite、Inngest） | PASS | 4 コンテナが起動し、Worker が Inngest に接続した |
| `mise run gate` | PASS | TS 144 件、services/api 329 件（98.75%）、services/doc 164 件（98.06%）、scripts 322 件、結合 16 件 |
| `mise run test:manual:ollama` | PASS | 4 件 |
| 実 Docling での PDF 解析 | NOT_RUN | 解析モデルを `cas-server.xethub.hf.co` から取得できず、`POST /api/v1/parse` が 500 になった |
| `mise run test:manual:e2e` | PASS（代替あり） | 4 件。Document Service だけ、結合テスト用の軽量パーサ（pypdfium2）に差し替えた |
| `mise run test:manual:nfr` | FAIL（代替あり） | 下記 |

非機能計測（Document Service は軽量パーサ）:

- 応答時間 p95: 8 エンドポイントすべて 4 ms 以下（上限 200 ms）
- ピークメモリ: 5.83 GB（上限 15.5 GB）。実 Docling のメモリは含まない
- parse から承認待ちまで: 180.2 秒の時点で分析中（上限 180 秒）。GPU のない 4 CPU での結果で、目標の Apple Silicon では未計測

## 残り

- 実 Docling を含む `test:manual:e2e` と `test:manual:nfr`（解析モデルを取得できる環境で実行する）
- WSL2、MLX
