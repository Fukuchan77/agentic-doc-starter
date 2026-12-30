# Product

プロダクトの目的と価値を記録する永続メモリ（機能カタログではない）。

## Purpose

`agentic-doc-starter` は、Agentic AI による証憑レビュー業務（経理・購買など）の本番移行を見据えた、
汎用ポリグロット（TypeScript + Python）基盤。ドメイン非依存の堅牢な土台を個人 Public リポジトリで確立し、
本格開発フェーズで Enterprise Private リポジトリへ移管する。

現状は骨組み段階: web の投入 API、worker のワークフロー、doc の解析、api の決定論ルールと監査台帳が
個別に存在し、worker の各ステップはスタブ。縦串 E2E（スタブ解消）が直近の完成条件。

## Users & Value

| User / persona | Need | Value delivered |
|----------------|------|-----------------|
| 起票者 | 証憑を投入し処理状態を確認する | 投入から承認・記録までが一本のワークフローで追える |
| 承認者 | HITL で承認・却下を判断する | 職務分掌（起票者≠承認者）と承認トークン単回消費が機械的に強制される |
| 基盤開発者 | 業務アプリを載せる土台が欲しい | 16〜24GB 端末でクラウド API キーなしに通しで動く。契約同期・CI・セキュリティ診断が最初から稼働 |

## Core Capabilities

- 証憑の解析・チャンク化（Docling + LlamaIndex）— 根拠位置（ページ・正規化 bbox）を保持する
- 決定論ルール + LLM 分析 — 金額検算・承認閾値は LLM に委ねず、LLM 失敗時は manual_review + HITL 必須へ倒す
- 耐久 HITL ワークフロー（Inngest）— 承認待ちを最大 7 日保持する
- 改ざん検知監査台帳 — 追記専用・ハッシュ連鎖で承認判断を記録する
- ローカルファーストの LLM ルーティング — 論理プロファイル（`fast` / `reasoning`）を env だけで Ollama/MLX から Azure/Anthropic/Google へ切替

## Product Principles

- **機械的強制を優先**: ガバナンス（SoD、トークン単回消費、オリジンポリシー、契約同期）は人の注意ではなく
  コードと CI で守る。
- **決定論ゲートは LLM の上位**: 業務検証の結果を LLM 出力で上書きできない。
- **欧米・日本オリジン限定**: 採用するモデル・埋め込み・OCR・ライブラリは US/EU/JP 発のものだけ。
  中国・ロシア発（qwen, deepseek, glm, bge, rapidocr, paddleocr 等）は使わない。
- **ローカル完結**: 開発者は外部送信もクラウドキーも無しに E2E 検証できる。
- **契約は FastAPI が正本**: TS 側はそこから生成した型に従う。
- **二重保守をしない**: 移管後は移管先が唯一の正本。履歴保全のため PR は merge commit。

## Out of Scope

- 現 spec では packages/db（Postgres 永続化）、packages/evals、SSE ストリーム実装、OIDC/JWT（Entra ID）は対象外
- 監査台帳・消費済みトークンの永続化（InMemory のため再起動で消える既知制限）
- 特定業務ドメイン（経理・購買）固有のロジック。基盤は汎用に保つ
