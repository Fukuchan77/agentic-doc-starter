# agentic-doc-starter-foundation — Do

## Implementation Log

### [2026-12-31 10:59] Wave 1（1.1・1.2）統合

- 方法: タスクごとのワークツリーで並列に実装し、`--no-ff` でマージした（`de739e7`、`9f5391b`）
- 統合後の検証: `mise run setup`、`pnpm install --frozen-lockfile`、`uv lock --check`（api・doc）、`mise run ci` がすべて終了コード 0。TypeScript 2 + 3 件、Python 9 + 10 件が合格。件数は着手前と同じ（新しいテストファイルはない）
- spec 参照の検査（`spec-refs.sh --base main`）: 0 件

### [2026-12-31 10:59] Task 1.1 Test Evidence

変更は `.gitignore` のみ（`760b402`）。テストファイルはなく、`git check-ignore` の終了コードで確認した。

**RED evidence**:

- `git check-ignore manual-results/20261230T000000Z-ollama.md` → 終了コード 1（期待 0）
- `apps/web/src/lib/` の確認は、規則が適用済みだったため RED を観測していない

**PROVE evidence**:

- Claim: lib が無視されない
  - Break applied: `/lib/` を `lib/` に戻した
  - Failure observed: `git check-ignore --no-index -v apps/web/src/lib/ai/registry.ts` が終了コード 0、`.gitignore:21:lib/` に一致。未追跡の `apps/web/src/lib/untracked-probe.ts` も無視された。`--no-index` なしのコマンドは、ファイルが追跡済みのため終了コード 1 のままで、この変異を検出しない
  - Restored: yes（`cmp` で一致、再実行は合格）
- Claim: manual-results が無視される
  - Break applied: `manual-results/` の行を消した
  - Failure observed: `git check-ignore manual-results/20261230T000000Z-ollama.md` が終了コード 1（期待 0）
  - Restored: yes（`cmp` で一致、再実行は合格）

### [2026-12-31 10:59] Task 1.2 Evidence

設定と依存の導入のみ（`c3a41cd`）。タスクの `_Prove:_` は none で、テストは追加していない。

- 変更前に満たされていなかった確認: `engineStrict`、`@vitest/coverage-v8`、`@playwright/test` と `test:e2e`、`@starter/service-clients`、Python の dev 依存、`test:scripts` の定義。変更後はすべて満たす
- `engineStrict` の効果: 複製で `engines.node` を `>=99.0.0` にすると `ERR_PNPM_UNSUPPORTED_ENGINE`、終了コード 1
- 依存: npm は 43 パッケージ追加、既存のバージョン変更なし、ビルドスクリプトの許可追加なし。`uv.lock` は dev グループの項目だけが増え、新しいパッケージはない
- 既知の状態: `mise run test:scripts` は `scripts/tests` がないため終了コード 4。`ci` には含めていない

### [2026-12-31] Wave 1 出荷判定: GO

- 記録を加えたツリーで `mise run ci` を再実行し、終了コード 0（TypeScript 2 + 3 件、Python 9 + 10 件）
- Codex レビュー: CRITICAL 0、HIGH 0、MEDIUM 1（`research.md` の依存表に PyYAML の行がない。後続対応）
