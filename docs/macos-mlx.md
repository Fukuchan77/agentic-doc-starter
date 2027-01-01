# macOS Apple Silicon (MLX) 運用ガイド

## 対象環境

- Apple Silicon Mac（`arm64`）、macOS 15 以上
- 推奨メモリ: 16 GB〜24 GB
- Linux / WSL2 は MLX 対象外です（Ollama を使用してください）

## 起動手順

```bash
export MLX_MODEL_NAME="<許可リスト内の MLX モデル名>"
mise run mlx:serve
```

## Ollama との排他利用

- `LOCAL_RAM_PROFILE=16gb` では Ollama と MLX を同時にロードできません。
- 切り替える際は片方のロード済みモデルを停止してから起動してください。
- 手動テスト実行前に `bash scripts/manual/preflight.sh mlx` で空きメモリ・OS・排他状態を確認できます。

## 思考（thinking）の無効化

- MLX プロファイルでは、モデルの思考を常にオフにしてリクエストします（`services/api/app/llm/factory.py`）。
- 思考が長くなると、モデルがツール呼び出しを誤ったタグで囲むことがあり、mlx-lm が構造化出力として認識できないためです。
- 構造化出力を得られなかった文書は `manual_review` になります。

## メモリの目安

- Docker 基盤 4 サービス合計: 最大 1.35 GB（Postgres 512m / Valkey 256m / Azurite 320m / Inngest 256m）
- 8B Q4 モデル + アプリ全体: 16 GB プロファイルで上限 15.5 GB 以内
