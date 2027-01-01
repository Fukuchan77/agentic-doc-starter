HEAD: 39716be8edc9cf80910a44eb251e8b7c8221ade51682b4aa8da49f9b4d7424c0

## Critique
### [HIGH] MLX 起動スクリプトがモデル許可リストとオリジン方針を迂回できる
**Location**: scripts/mlx-serve.sh:25  
**Issue**: `mlx-serve.sh` が任意の環境変数または位置引数をモデル名としてそのまま `uvx` に渡すため、禁止オリジンのモデルを起動でき、さらに許可済みモデル ID の直接記述も残っています。  
**Evidence**: `model="${MLX_MODEL_NAME:-ibm-granite/granite-4.2-8b-q4-mlx}"` および `model="$1"`（scripts/mlx-serve.sh:25-29）；しかも gate はこのファイルを `# Reason: standalone Apple Silicon MLX launcher ...` として除外しています（scripts/forbid-model-ids.sh:93-94）。`.sdd/memory/constitution.md:35-45` は US/EU/JP オリジン限定、3 つの正本以外へのモデル ID リテラル記述禁止、Settings validator を迂回するコードの禁止を定めています。  
**Confidence**: high  
**Proof**: `scripts/tests/test_check_origin_policy.py` に、`MLX_MODEL_NAME` または位置引数へ禁止トークンを与えた場合に `uvx` 実行前に失敗することを確認するスタブ付き回帰テストを追加し、`mise run test:scripts` を実行する。現状では `qwen` 系の値も `--model "$model"` / `serve "$model"` に到達します。  
**Fix**: モデルのフォールバックと任意の位置引数上書きを削除し、許可リストで検証済みの `LLM_PROFILE_FAST` からのみ MLX のモデル名を導出するか、同じ正本を使う検証用エントリポイントを経由させる。`scripts/mlx-serve.sh` の gate 除外を取り除き、禁止・未許可モデルを拒否する回帰テストを追加する。

### [HIGH] コレクション構文に置いた Embedding モデル ID を gate が検出できない (prior: stands)
**Location**: scripts/forbid-model-ids.sh:98  
**Issue**: 検出正規表現が `=` または `:` の直後にモデル文字列が直置きされる形式だけを対象にするため、配列・マップ・JSON/YAML のコレクション内に置いた許可済み Embedding モデル ID を容易に迂回できます。  
**Evidence**: `CODE_PATTERN='[:=][[:space:]]*["'\''`][...](...)'`（scripts/forbid-model-ids.sh:98）は、`const models = ["embeddinggemma"];` の `[` の後ろにある文字列へ一致しません。同様に `models: [embeddinggemma]` も `DATA_PATTERN`（scripts/forbid-model-ids.sh:99）の対象外です。これは前回成立した「許可済み Embedding モデルのハードコードを検出できない」という指摘の未解消な迂回経路であり、`.sdd/memory/constitution.md:41-45` のモデル ID の配置制約および spec 10.1（spec.md:241）に反します。  
**Confidence**: high  
**Proof**: `scripts/tests/test_forbid_model_ids.py` に `apps/x/a.ts: const models = ["embeddinggemma"];`、`services/x/a.py: MODELS = ["granite-embedding:278m"]`、`services/x/a.yaml: models: [embeddinggemma]` を追加して `mise run test:scripts` を実行する。現状の gate はこれらを exit 0 で通します。  
**Fix**: 代入値のコンテナ構文内も対象にする検出へ拡張し、少なくとも TS/Python の配列・辞書と JSON/YAML/TOML の配列・リストについて、全許可済みチャット／Embedding ファミリーの違反例を回帰テストに追加する。

### [MEDIUM] 手動テストの target 別 preflight が要求された前提条件を網羅していない
**Location**: scripts/manual/preflight.sh:277  
**Issue**: `ollama`／`mlx` target は infra・各サービス・Worker・Playwright を検査せず、`e2e` target は LLM バックエンドとモデル取得済み状態を検査しないため、不足した前提条件を列挙して未実行にするという契約を満たしません。  
**Evidence**: Requirement 15.3 は「対象バックエンド、必要なモデル、`dev:infra`、各サービス、ブラウザ、空きメモリ」を前提として検査することを要求しています（specs/agentic-doc-starter-foundation/spec.md:324）。plan も同じ検査項目を `preflight.sh <ollama|mlx|e2e|nfr>` の要件として列挙しています（specs/agentic-doc-starter-foundation/plan.md:408）。しかし dispatch は `ollama` で `check_ollama_backend_and_model`、メモリ、排他だけを呼び（scripts/manual/preflight.sh:277-282）、`mlx` でも同様です（scripts/manual/preflight.sh:283-288）。  
**Confidence**: medium  
**Proof**: `ollama` バックエンドとメモリだけを OK にし、Docker・`/health`・Worker・Playwright を失敗させるスタブテストを `scripts/tests/test_manual_scripts.py` に追加する。現状は `preflight.sh ollama` が exit 0 になり、要求された不足項目を出力しません。  
**Fix**: 全 target で要求済みの前提条件を検査するか、target ごとに不要な前提条件がある設計判断を spec/plan へ明記して承認を得る。現行の要件に従うなら、`ollama`／`mlx` に `check_infra_and_services` とブラウザ検査を、`e2e` に選択中バックエンドとモデルの検査を追加する。

## Verdict
REJECT

## Adjudication

| 指摘 | 判断 | 根拠 |
|------|------|------|
| [HIGH] `scripts/mlx-serve.sh:25` がモデル許可リストとオリジン方針を迂回できる（フォールバック直書き・任意モデル受理・`forbid-model-ids.sh:94` の除外） | stands | `scripts/mlx-serve.sh:25-29` に `ibm-granite/granite-4.2-8b-q4-mlx` の直書きと無検証の `MLX_MODEL_NAME`/`$1` 受理があり、`scripts/forbid-model-ids.sh:94` が同ファイルを除外している。`.sdd/memory/constitution.md:35-45`（オリジン限定・3 正本以外へのモデル ID 記載禁止・validator 迂回禁止）に違反 |
| [HIGH] `scripts/forbid-model-ids.sh:98` がコレクション構文内の Embedding モデル ID を検出できない | stands | `const models = ["embeddinggemma"];` / `MODELS = ["granite-embedding:278m"]` / `models: [embeddinggemma]` に対し `bash scripts/forbid-model-ids.sh --root "$tmp"` が `OK`（exit 0）になることを再現確認。配列・マップ等の代入構文による迂回が成立する |
| [MEDIUM] `scripts/manual/preflight.sh:277` の target 別 preflight が Requirement 15.3 の全項目を網羅していない | stands（フォローアップ） | `ollama`/`mlx` は `dev:infra`・各サービス・Playwright を検査せず、`e2e` は LLM バックエンド・モデルを検査しない。`ollama`/`mlx` は `services/api/manual_tests` 単体実行のため意図的な分離だが、`e2e` での LLM バックエンド検査や target 別検査範囲の明文化は後続で整理が必要 |

判定: **NO-GO**（`REQUEST_CHANGES` — HIGH 2 件が成立、MEDIUM 1 件はフォローアップ）。影響タスク `14.1`・`14.2` を `- [ ]` に戻し、コミットを行わず停止する。
