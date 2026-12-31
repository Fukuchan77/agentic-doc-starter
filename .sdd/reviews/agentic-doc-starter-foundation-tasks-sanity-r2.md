# タスクグラフ再レビュー（第 2 回・最終）: agentic-doc-starter-foundation

- 対象: 第 1 回の指摘 F1〜F32 への修正差分だけ（`specs/agentic-doc-starter-foundation/` の未コミット差分、`services/doc/app/parsing.py` とそのテスト、`docs/known-limitations.md`）
- 基準: HEAD `71f5156` と作業ツリー
- 第 1 回の報告: `.sdd/reviews/agentic-doc-starter-foundation-tasks-sanity.md`

## 結論

F1〜F32 はすべて解消した（F23 は意図的に残した 2 タスクを LOW の注記とする）。修正で新しく入った欠陥は MEDIUM 1 件、LOW 5 件。CRITICAL と HIGH はない。N1 の 1 行を直せば PASS にできる。

## F1〜F32 の状態

タスク番号は tasks.md のもの。引用は判定の決め手になった記述。

| ID | 状態 | 決め手 |
|----|------|--------|
| F1 | 解消 | spec 3.2「許可リスト（`.pdf` `.pptx` `.xlsx`）」、8.4「PPTX と XLSX を解析すると、どちらも座標が 1 件以上あり」。`parsing.py` の許可形式も 3 種 |
| F2 | 解消 | 13.4「テストエンジンは再試行を再現しないため 1 回の失敗で確定する。再試行回数は 11.4 の `retries: 3` で検査する」 |
| F3 | 解消 | 4.2・5.2・7.1 が `threading.Event` で先行スレッドを止める（「切り替わりの運に頼らない」） |
| F4 | 解消 | 2.3「`ACCESS_GUARD` のない環境でも import と `mise run contracts:gen` が終了コード 0」 |
| F5 | 解消 | `packages/schemas/src/generated/` が 2.2・2.3・3.1・5.3・6.3・7.2 の `_Boundary:_` にある |
| F6 | 解消 | 5.1 `_Depends:_ 3.1, 2.2`、5.2 `_Depends:_ 5.1, 4.2, 2.3` |
| F7 | 解消 | 11.2 `_Depends:_ 11.1, 10.2, 9.3`、12.1 `_Depends:_ 9.1, 9.3, 10.2` |
| F8 | 解消 | 1.2「`test` は `vitest run --passWithNoTests`」「10.1 で両方とも実際の検査に変える」 |
| F9 | 解消 | 14.5 の `_Boundary:_` に `security-daily.yml`、「SHA 固定と権限のジョブ単位化もここで行う」 |
| F10 | 解消 | 14.4「一時的に `it.skip` を 1 件置くと終了コード 1」、変異「`test:ts` からスクリプトの呼び出しを外す」 |
| F11 | 解消 | 10.1 に `tsconfig.json` と `tsc --noEmit`、10.2 の変異が `ledger_hash` → `z.number()` |
| F12 | 解消 | 9.2 の `_Depends:_` に 6.3 |
| F13 | 解消 | 14.4 `_Depends:_ 9.2, 9.3, 14.1, 14.2`、「TypeScript 側の下限は 11.1 と 12.3 が持つ」。同種の欠陥が別の箇所に 1 件（N1） |
| F14 | 解消 | plan C2「取得済みのロックの中で動き、ロックを取り直さない」 |
| F15 | 解消 | 5.3「`completed` への更新は、どの状態からでも 409（`/commit` だけが設定する）」 |
| F16 | 解消 | 11.4 が `mark-expired` の 409 から commit へ進む経路と `LEDGER_ENTRY_MISSING` を持つ。要件 2.9 を追加 |
| F17 | 解消 | 8.2 が「`.xlsx` の中身が PPTX・DOCX・単なる ZIP」を 415 とし、変異は「ZIP なら受理する」 |
| F18 | 解消 | 12.4 が取得処理とタイマーを注入。画面遷移は `deferred to 15.3` で、15.3 に `(from 12.4)` がある |
| F19 | 解消 | 15.3 と 15.4 の `_Depends:_` が `12.6, 13.2, 14.3, 14.4, 15.1` で、推移的に 11.4 と 7.2 へ届く |
| F20 | 解消 | 14.6「このワークフローの作業コピーの中だけで緩めてロックし直し」 |
| F21 | 解消 | 15.2「`pytest manual_tests --no-cov` を実行し、全件成功なら終了コード 0」（所在は N4） |
| F22 | 解消 | 12.1「呼び出し時に例外（import では例外にしない）」、「`staging` では 404」 |
| F23 | 解消（注記あり） | 提案した最小の分割（2.2・8.4・12.1・12.4）を実施。14.4 と 16.4 は意図的に大きいまま |
| F24 | 解消 | 1.2「`services/api` の dev 依存に `pyyaml`」「`mise.toml` の `test:scripts`」 |
| F25 | 解消 | 6.2 と 13.1 がどちらも `timeout_seconds` |
| F26 | 解消 | 8.4「`CHUNK_STRATEGY` は `hybrid` だけを受理」 |
| F27 | 解消 | 9.2「JSON の 2 ファイルにはコメントを書けないため対象外」 |
| F28 | 解消 | 6.3「`"100"` と `"100.00"` は等しい」、plan C3 と Error Handling も一致 |
| F29 | 解消 | 12.2 と 12.3 が `INVALID_RESPONSE` を 502 `UPSTREAM_UNAVAILABLE` に写す |
| F30 | 解消 | 15.1「`preflight.sh <ollama\|mlx\|e2e\|nfr>`」、17.2 も同じ名前 |
| F31 | 解消 | 6.3 と 7.1 に `caplog` の変異、7.1 が `compare_digest` をスパイで確認 |
| F32 | 解消 | 14.6「`docker-compose.yml` の 4 イメージ」 |

## 修正で入った新しい指摘

### N1 — MEDIUM（確度: 高）14.4 が、依存していない 8.5 の成果を完了条件にしている

- 根拠: 14.4 の Done when に「services/doc も同じ下限を持つ」（`--cov-fail-under=80`）がある。この下限を設定するのは 8.5（「ブランチカバレッジが 80% 未満なら `pytest` が失敗する」）。
- 14.4 の `_Depends:_` は `9.2, 9.3, 14.1, 14.2` で、推移的にたどっても 8.5 に届かない（8.1 まで）。`services/doc/pyproject.toml` は 14.4 の `_Boundary:_` にもない。
- 影響: `_Depends:_` だけを見て順序を決めると、8.5 より先に 14.4 が始まり、境界の中では完了条件を満たせない。番号順に進めれば起きない。
- 修正: 14.4 の `_Depends:_` に `8.5` を加える。または、この句を削って 8.5 に任せる。

### N2 — LOW（確度: 高）plan の同時実行テストの説明が古い

- 根拠: plan.md 870 行「`threading.Barrier` で 20 スレッドを同時に開始し、成功 1・409 が 19」。tasks.md の 4.2・5.2・7.1 は `threading.Event` で止める方式に変わり、`Barrier` は残っていない。
- 影響: plan に従って実装すると、F3 で問題にした変異が赤にならないテストに戻る。
- 修正: 870 行を Event 方式の説明に置き換える。

### N3 — LOW（確度: 高）plan C2 の `locked` の戻り値の型が本文と合わない

- 根拠: plan.md 203 行は `locked(tenant_id, job_id) -> ContextManager[JobRecord]`、204 行は「`locked` が返すハンドルの操作で、判断の記録とトークンの消費を行う」。
- 修正: 戻り値を、ジョブと `record_decision` を持つハンドルの型にする。

### N4 — LOW（確度: 中）`--no-cov` を書く場所が 15.2 の境界の外にある

- 根拠: 15.2 は「`mise run test:manual:ollama` は `pytest manual_tests --no-cov` を実行し」と定め、変異も「`--no-cov` を外す」。コマンドの置き場所は `mise.toml`（14.4）か `scripts/manual/run.sh`（15.1）で、どちらも 15.2 の `_Boundary:_` にない。14.4 と 15.1 には `--no-cov` の記述がない。
- 修正: 14.4 か 15.1 の Done when に `--no-cov` を書く。または 15.2 の `_Boundary:_` に該当ファイルを加える。

### N5 — LOW（確度: 中）8.4 のテスト用 PPTX・XLSX の生成手段が宣言されていない

- 根拠: 8.4 は「テスト中に生成した PPTX と XLSX」を使う。`python-pptx` と `openpyxl` は `services/doc` の環境に入っているが、`services/doc/pyproject.toml`・plan.md・tasks.md のどこにも名前がない（推移的な依存のみ）。1.2 は `pypdfium2` と `pyyaml` を明示している。
- 修正: 1.2 の `services/doc` の dev 依存に 2 つを加える。または、推移的な依存を使うと 8.4 に書く。

### N6 — LOW（確度: 低〜中）`next build` を初めて確認するのが、直す場所を境界に持たない 12.6 である

- 根拠: `next build` の成功を求めるのは 12.6 だけ。12.1 の `lib/server-deps.ts` は環境変数を検証して依存を組み立てるが、検証の時点（import 時か呼び出し時か）を定めていない。import 時なら、環境変数のないビルドで失敗し得る。`server-deps.ts` は 12.6 の `_Boundary:_` にない。実装がまだないため、実際の失敗は確認していない。
- 修正: 12.1 に「`server-deps.ts` は呼び出し時に検証する」と書く。ソースのみのパッケージ `@starter/service-clients` を `transpilePackages` に加える件も、12.6 に書いておくとよい。

### 注記（対応不要）

- 14.4 と 16.4 は 1 タスクとして大きい。意図的な判断として扱い、判定には含めない。
- 2.2/3.1、2.3/3.1、6.3/7.2、11.1/12.1、16.2/16.3、16.3/16.4 は、依存関係がないまま同じファイルを触る。どれも `(P)` ではないので、番号順に進めれば衝突しない。

## 確認したこと

- 依存関係をスクリプトで検査: 後方のタスクや存在しないタスクへの依存は 0 件。`_Boundary:_` のパスはすべて plan にある。
- 要件の対応: spec の 165 項目すべてがタスクに対応し、存在しない番号への参照は 0 件。
- `deferred to` の先のタスクには、すべて対応する `(from X.Y)` がある。
- `services/doc`: pytest 10 件成功（カバレッジ 77%。80% の下限は 8.5 で入るため現時点では対象外）。ruff check、ruff format --check、pyright はいずれも指摘なし。
- `spec-refs.sh`: 違反 0 件。
- HTML・DOCX・CSV の残り: plan、spec、AGENTS.md、README、steering、`.env.example`、apps、packages を検索し、残っているのは「未対応」としての記述だけ。

確認していないこと: `mise run ci` の全体実行。F3 の変異が赤になることは、記述からの推論であり実行していない（実装がまだない）。

NEEDS_FIXES
