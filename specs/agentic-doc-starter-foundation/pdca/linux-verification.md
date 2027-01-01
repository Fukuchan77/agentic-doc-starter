# Linux での検証結果（2027-01-01）

対象は `main` の 8a4b46e。17.2 で `NOT_RUN` だった Linux の確認である。実 Docling を含めて一通り動いたが、**非機能計測の通し時間は上限を超え、E2E は 2 回のうち 1 回で時間切れが出た**（要件の Portability）。

## 環境

- クラウド上の Linux コンテナ: Ubuntu 24.04.5 LTS、カーネル 6.18.44、x86_64、4 CPU、メモリ 15 GiB、GPU なし。WSL2 と実機の Linux では確認していない
- Docker 29.10.2、Docker Compose 5.8.1、Tesseract（jpn、eng）、Ollama 0.40.26
- モデル: `ollama:granite4.2:3b`（`.env.example` の既定は 8b。CPU だけのため 3b にした）

## 手順

README の `cp .env.example .env` → `mise run setup` → `mise run dev:infra` → `dev:api` / `dev:doc` / `dev:web` / `dev:worker` を実行した。この環境の制約で、次の変更が必要だった。

- `api.osv.dev` に接続できないため、`mise.local.toml` で `UV_MALWARE_CHECK=0` にした
- mise のレジストリに接続できないため、Node 26.15.1、pnpm 12.31.0、uv 0.14.0 は PATH のものを使った
- Playwright のブラウザを取得できないため、導入済みの Chromium（revision 1243）を使った
- Docling の解析モデルは、`huggingface.co` に加えて配信元の `cas-server.xethub.hf.co` と `us.aws.cdn.hf.co` をネットワーク設定で許可して取得した

## 結果

| 項目 | 結果 | 内容 |
|---|---|---|
| `mise run dev:infra`（Postgres、Valkey、Azurite、Inngest） | PASS | 4 コンテナが起動し、Worker が Inngest に接続した |
| `mise run gate` | PASS | TS 144 件、services/api 329 件（98.75%）、services/doc 164 件（98.06%）、scripts 322 件、結合 16 件 |
| `mise run test:manual:ollama` | PASS | 4 件 |
| 実 Docling での PDF 解析 | PASS | `POST /api/v1/parse` が 200 を返し、本文と根拠の座標が取れた |
| `mise run test:manual:e2e` 1 回目 | FAIL | 4 件中 2 件成功。2 件は分析が時間切れになり、180 秒後も分析中だった |
| `mise run test:manual:e2e` 2 回目 | PASS | 4 件（1.5〜2.4 分）。コードと設定は変えていない |
| `mise run test:manual:nfr` | FAIL | 下記 |

非機能計測:

- 応答時間 p95: 8 エンドポイントすべて 5 ms 以下（上限 200 ms）
- ピークメモリ: 6.93 GB（上限 15.5 GB）
- parse から承認待ちまで: 180.2 秒の時点で分析中（上限 180 秒）。GPU のない 4 CPU での結果。Apple Silicon では上限内だった（`check.md`）

時間切れについて: API のログには `Document analysis failed: reason=timeout` が出ていた。PDF の解析ではなく、CPU での LLM の分析が上限に近いことが原因と考えられる（推定）。

解析モデルを取得できなかった最初の実行では、Document Service を結合テスト用の軽量パーサに差し替えて、E2E は 4 件成功、非機能計測は同じく通し時間で FAIL だった。

## 残り

- GPU のある、または速い Linux 機で通し時間を計測する
- WSL2
