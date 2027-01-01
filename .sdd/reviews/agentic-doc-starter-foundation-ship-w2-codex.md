HEAD: 39716be8edc9cf80910a44eb251e8b7c8221ade51682b4aa8da49f9b4d7424c0

## Critique
### [HIGH] 手動実行スクリプトが許可リスト外の場所にモデル ID を直接埋め込んでいる
**Location**: scripts/manual/preflight.sh:47
**Issue**: Wave 2 で追加した手動実行スクリプトがモデル ID を直接のデフォルト値として保持しており、モデル ID を許可リスト正本以外に書かないというオリジン・サプライチェーン規則に違反している。
**Evidence**: `ollama_profile="${LLM_PROFILE_FAST:-ollama:granite4.2:8b}"` および `mlx_model="${MLX_MODEL_NAME:-ibm-granite/granite-4.2-8b-q4-mlx}"`；`.sdd/memory/constitution.md:41-45` は「モデル ID リテラルをこれら以外（テストを除く）に MUST NOT 書かない」とし、`scripts/manual/run.sh:38-41` にも同じ直接埋め込みがある。
**Confidence**: high
**Proof**: `rg -n 'ollama:granite4\.2:8b|ibm-granite/granite-4\.2-8b-q4-mlx' scripts/manual` は、許可リスト正本外にある新規のリテラルを示す。
**Fix**: 手動スクリプトからモデル ID のフォールバック値を削除し、設定済み環境変数を必須の前提条件として検査して不足時は `MISSING` にする；併せてポリシー検査を拡張し、同じ逸脱を `scripts/` 配下で再導入できないようにする。

### [HIGH] `forbid-model-ids` が許可済み Embedding モデルのハードコードを検出できない
**Location**: scripts/forbid-model-ids.sh:91
**Issue**: 検出正規表現が `embeddinggemma`、`granite-embedding:278m`、`ruri-v3-310m` などの実際に許可されたモデル ID を対象外にしており、ポリシーゲートを容易に回避できる。
**Evidence**: `MODEL_FAMILIES='...|granite[0-9]|gemma[0-9]|...'` は `embeddinggemma` と `granite-embedding` に一致しない一方、`services/doc/app/config.py:15-18` は `"ollama:embeddinggemma"` と `"ollama:granite-embedding:278m"` を許可リストに含める。`specs/agentic-doc-starter-foundation/spec.md:241` は代入形式のモデル ID リテラルを 1 件でも検出すれば失敗することを要求し、`.sdd/memory/constitution.md:41-45` も設定正本外のモデル ID を禁止している。
**Confidence**: high
**Proof**: `tmp=$(mktemp -d); mkdir -p "$tmp/apps/x"; printf 'const model = \"embeddinggemma\";\\n' > "$tmp/apps/x/a.ts"; bash scripts/forbid-model-ids.sh --root "$tmp"; rm -rf "$tmp"` は、現実装では `OK`／終了コード 0 となるはずである。
**Fix**: 正規表現を既知のチャット系だけでなく、3 つの許可リスト正本に存在する全モデル ID の形式を検出するものに変更する；少なくとも `embeddinggemma`、`granite-embedding:278m`、HF の Granite/Ruri ID を使う違反例を `test_forbid_model_ids.py` に追加する。

### [LOW] Task 8.3 は Done when と異なる座標値をテストして完了扱いにしている
**Location**: services/doc/tests/test_grounding.py:54
**Issue**: Task 8.3 の完了条件が指定する同一入力の `y1=0.8` ではなく、テストと実装は `y1=0.2` を正としており、未承認の受入条件逸脱のままタスクを完了にしている。
**Evidence**: `services/doc/tests/test_grounding.py:27-29,53-54` は `b=673.6, t=757.8` に対して `assert first.y1 == pytest.approx(0.2, abs=1e-9)` とするが、`specs/agentic-doc-starter-foundation/tasks.md:247` は同じ bbox に `y1=0.8` を要求する。さらに `specs/agentic-doc-starter-foundation/pdca/do.md:71` はこの差異を明記している。
**Confidence**: high
**Proof**: `rg -n 'b=673\\.6|first\\.y1|y1=0\\.8' services/doc/tests/test_grounding.py specs/agentic-doc-starter-foundation/tasks.md` で、同じ入力に対する期待値の不一致を確認できる。
**Fix**: 正しい Docling 座標変換が `0.2` であるなら、受入条件を `0.2` に訂正する仕様上の判断・承認を記録してからテストとタスクを整合させる；それまでは 8.3 を完了扱いにしない。

## Verdict
REQUEST_CHANGES

## Adjudication

| 指摘 | 判断 | 根拠 |
|------|------|------|
| [HIGH] 手動実行スクリプトがモデル ID を直接埋め込んでいる（`scripts/manual/preflight.sh:47,49`, `scripts/manual/run.sh:38,41`） | stands | `grep` でフォールバック値（`ollama:granite4.2:8b`・`ibm-granite/granite-4.2-8b-q4-mlx`）を再現確認。憲章（`.sdd/memory/constitution.md:41-45`）は許可リスト正本以外（テスト除く）へのモデル ID リテラル記載を禁止している |
| [HIGH] `forbid-model-ids.sh` が許可済み Embedding モデルを検出できない（`scripts/forbid-model-ids.sh:91`） | stands | `const model = "embeddinggemma";` に対して `bash scripts/forbid-model-ids.sh --root "$tmp"` が `OK`（exit 0）になることを再現確認。`granite-embedding:278m`・`ruri-v3-310m` 等も検出漏れ |
| [LOW] Task 8.3 の `_Done when:_`（`y1=0.8`）と実装・テスト（`y1=0.2`）の不一致（`services/doc/tests/test_grounding.py:54`） | stands（ユーザー確認へエスカレーション） | 数学的・Docling `BoundingBox.to_top_left_origin(842.0)` 上は `b=673.6, t=757.8` → `y0=0.1, y1=0.2`（`y1=0.8` は `b=168.4`）。仕様の期待値を自動改変できないため、タスク 8.3 の `_Done when:_` 訂正の承認をユーザーに求める |

判定: **NO-GO**（HIGH 2 件が成立、LOW 1 件は仕様値の訂正確認をエスカレーション）。`14.1`・`15.1`・`8.3` を `- [ ]` に戻し、コミットおよび wave-shipped を行わず停止する。
