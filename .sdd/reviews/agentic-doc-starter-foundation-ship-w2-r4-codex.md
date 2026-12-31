HEAD: 39716be8edc9cf80910a44eb251e8b7c8221ade51682b4aa8da49f9b4d7424c0

## Critique
### [HIGH] 対象外の拡張子に置かれたモデル ID がゲートを通過する
**Location**: scripts/forbid-model-ids.sh:156-157
**Issue**: 10.1 が指定するディレクトリ全体を対象にせず、スキャン対象外の `.js` などに置かれたモデル ID は検出されません。
**Evidence**: 10.1 は `apps/`・`packages/`・`services/` 配下を対象としていますが、コード用の glob は `*.ts`・`*.tsx`・`*.mts`・`*.py`・`*.sh` に限られています。
**Confidence**: high
**Proof**: `apps/x/a.js` に `const model = "gpt-5";` を置き、`_run_gate(root=tmp_path)` の終了コードを確認すると、現状は検出されず `0` になります。
**Fix**: 要件の範囲に含まれる実行可能なソース形式（少なくとも `.js` 等）を走査対象に加え、未検出ケースを回帰テストに追加してください。

### [MEDIUM] 行頭のジェネレーター構文をコメントと誤認してコードを隠す
**Location**: scripts/forbid-model-ids.sh:114, 122
**Issue**: `.ts` の行頭が `* ` の実コードもブロックコメント行と判定して除外し、その行にある代入形式のモデル ID を見逃します。
**Evidence**: `BLOCK_COMMENT` は行頭の `*` の後が空白ならコメント候補とし、`CODE_AFTER_BLOCK` に一致しない行を破棄しますが、ECMAScript には `* PropertyName (...) { ... }` 形式のジェネレーターメソッドがあります。([262.ecma-international.org](https://262.ecma-international.org/11.0/?utm_source=openai))
**Confidence**: high
**Proof**: `const source = {\n  * model() { const model = "gpt-5"; yield model; },\n};` を `.ts` に置く回帰テストでは、現状その行がフィルターで捨てられ、ゲートが違反を報告しません。
**Fix**: 行頭の `*` だけでコメントと判定せず、コメント状態を考慮する除外処理に変更し、このジェネレーター構文を回帰テストに追加してください。

### [LOW] ブロックコメント直後の行コメントを含むコメント専用行が除外されない (prior: stands)
**Location**: scripts/forbid-model-ids.sh:122
**Issue**: `/* ... */ // ...` のようにコメントだけで構成された行でも、ブロックコメント終端後の `//` をコード扱いして禁止トークンを誤検出します。
**Evidence**: `CODE_AFTER_BLOCK` は `*/` の後にある空白以外の文字をコード扱いしますが、10.1 は「コメントだけの行は対象外」と定めています。
**Confidence**: high
**Proof**: `.ts` に `/* "qwen" */ // note` だけを置く回帰テストでは、現状ゲートが違反として報告します。
**Fix**: ブロックコメント終端の後が行コメントのみの場合もコメント専用行として除外し、回帰テストに追加してください。

### [LOW] 禁止トークンで始まる説明文字列をモデル ID として誤検出する
**Location**: scripts/forbid-model-ids.sh:108-109
**Issue**: 禁止トークンの後続文字やモデル ID の代入文脈を検証しないため、`"qwen2.5 is prohibited"` のような説明文字列まで違反になります。
**Evidence**: `PROHIBITED_CODE_PATTERN` は引用符の後に禁止トークンが現れるだけで一致し、10.1 が対象とする「モデル ID リテラル」に限定していません。
**Confidence**: high
**Proof**: `.ts` に `const note = "qwen2.5 is prohibited";` だけを置く回帰テストでは、現状ゲートが違反として報告します。
**Fix**: モデル ID の形状またはモデル設定の値としての文脈を検証し、通常の説明文字列が通るテストを追加してください。

## Verdict
REQUEST_CHANGES
## Adjudication

| 指摘 | 判断 | 根拠 |
|------|------|------|
| [HIGH] `.js` などが走査対象外 | stands | `apps/x/a.js` の `const model = "gpt-5";` が exit 0。`HEAD` の走査対象にも `.js` はなく、追跡中の JS 系ファイルは現時点で 0 件 |
| [MEDIUM] 行頭 `* ` のコードをコメントと誤認 | stands | ジェネレーターメソッドの行に書いた `"gpt-5"` が exit 0。今回のコメント除外で生じた |
| [LOW] `/* ... */ // ...` だけの行が違反になる | stands（フォローアップ） | exit 1 を再現 |
| [LOW] 禁止トークンで始まる説明文字列が違反になる | stands（フォローアップ） | exit 1 を再現 |

判定: **NO-GO**（HIGH 1 件が成立）。承認された追加の是正は 1 回のため、利用者の判断を待つ。
