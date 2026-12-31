HEAD: 31e3eac22dfb351afd580fa7674a3ead861095c3967788ddad03cceb23e80579

## Critique
### [MEDIUM] Allowlist 同期検査がブロックコメント内の値を有効項目として数える
**Location**: scripts/check-allowlist-sync.py:26-29
**Issue**: TypeScript 配列から `//` コメントしか除去しないため、ブロックコメント内のモデル名が実在する項目として数えられ、不一致を見逃します。
**Evidence**: `re.sub(r"//[^\n]*", "", ...)` の後に引用文字列を抽出していますが、9.6 は許可リストの不一致を自動テストで検知するよう求めています（spec.md:229）。
**Confidence**: high
**Proof**: 同期検査用の一時リポジトリで TypeScript の有効項目を `/* "google:gemini-pro", */` に置き換え、Python 側には残した状態を検査すると、現在の抽出処理は一致扱いにします。
**Fix**: TypeScript の配列を構文解析するか、コメントを正しく除去してから値を抽出し、この不一致を検出する回帰テストを追加してください。

### [MEDIUM] `APP_ENV` が未設定だと `local` にフォールバックする
**Location**: packages/config/src/runtime-env.ts:18
**Issue**: `APP_ENV` が欠落しても `local` として扱われるため、環境設定ミスが開発モードとして解釈されます。
**Evidence**: `APP_ENV: z.enum(["local", "staging", "production"]).default("local")`。計画では `/api/dev/identity` は `APP_ENV=local` の場合のみとしています（plan.md:363）。
**Confidence**: medium
**Proof**: `APP_ENV` を省略した環境で `parseRuntimeEnv()` を呼ぶと、現在は例外ではなく `APP_ENV === "local"` が返ります。
**Fix**: 共通ランタイム環境パーサーでは `APP_ENV` を必須にし、未設定なら失敗するテストを追加してください。

### [LOW] `INNGEST_DEV` の値を実質検証していない
**Location**: packages/config/src/runtime-env.ts:16
**Issue**: 任意の文字列と未設定を許すため、不正な Inngest モード値でも環境検証を通過します。
**Evidence**: `INNGEST_DEV: z.string().optional()`。9.3 は `INNGEST_DEV` を含む環境変数を Zod で検証するよう指定し、plan.md:565 では例として値 `1` を示しています。
**Confidence**: medium
**Proof**: `parseRuntimeEnv({...VALID_ENV, INNGEST_DEV: "not-a-mode"})` が現在は成功することを確認するテストを追加すると再現できます。
**Fix**: 使用する Inngest のモード値を制約するスキーマを定義し、未設定を許すかも明示してテストしてください。

### [LOW] 予期しない例外のログに承認トークンが含まれる可能性がある
**Location**: services/api/app/errors.py:76
**Issue**: 例外メッセージを含むログを無条件に出すため、承認トークンを含む予期しない例外が発生するとトークンがログに記録されます。
**Evidence**: `logger.exception(..., exc_info=exc)` は例外情報をログ出力しますが、Requirement 6.10 は承認トークンをログに出さないよう定めています（spec.md:180）。
**Confidence**: medium
**Proof**: テスト用ルートで `RuntimeError` にトークン値を含めて発生させ、ログを捕捉すると、現状のハンドラーがその値を記録します。
**Fix**: リクエスト由来の機密値を含み得る例外メッセージや traceback を出さず、安全な識別情報だけをログに記録してください。

### [LOW] ハッシュ対象の日時を UTC に正規化していない
**Location**: services/api/app/hitl/chain.py:51
**Issue**: `datetime.isoformat()` が入力のタイムゾーン表現をそのまま使うため、同じ時刻でも UTC 以外の表現や naive datetime では異なるハッシュになります。
**Evidence**: `recorded_at.isoformat()` をそのまま JSON に含めていますが、plan.md:256 は `recorded_at` を UTC の ISO 8601 と定めています。
**Confidence**: high
**Proof**: 同一時刻を `+00:00` と `+01:00` の異なる aware datetime で渡し、`compute_entry_hash` の結果が異なることを確認するテストで再現できます。
**Fix**: ハッシュ計算前に UTC へ正規化し、naive datetime は拒否するか明示的に扱うテストを追加してください。

## Verdict
APPROVE_WITH_NOTES


## Adjudication

| Finding | Decision | Evidence |
| --- | --- | --- |
| [MEDIUM] Allowlist 同期検査がブロックコメント内の値を有効項目として数える | stands | `scripts/check-allowlist-sync.py:26` は `//` のみ除去し `/* ... */` を除去しない（フォローアップで対応） |
| [MEDIUM] `APP_ENV` が未設定だと `local` にフォールバックする | stands | `packages/config/src/runtime-env.ts:18` に `.default("local")` がある（フォローアップで対応） |
| [LOW] `INNGEST_DEV` の値を実質検証していない | stands | `packages/config/src/runtime-env.ts:16` が `z.string().optional()`（フォローアップで対応） |
| [LOW] 予期しない例外のログに承認トークンが含まれる可能性がある | stands | `services/api/app/errors.py:76` が `logger.exception(..., exc_info=exc)` を出力（フォローアップで対応） |
| [LOW] ハッシュ対象の日時を UTC に正規化していない | stands | `services/api/app/hitl/chain.py:51` が `recorded_at.isoformat()` をそのまま使用（フォローアップで対応） |

Caller verdict: **APPROVE_WITH_NOTES** (CRITICAL 0 / HIGH 0 / MEDIUM 2 / LOW 3 → GO).
