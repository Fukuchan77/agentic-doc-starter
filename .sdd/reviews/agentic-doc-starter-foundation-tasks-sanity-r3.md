# タスクグラフ再レビュー（第 3 回・追加分）: agentic-doc-starter-foundation

- 対象: 第 2 回の指摘 N1〜N6 への修正だけ（`specs/agentic-doc-starter-foundation/` の plan.md・research.md・tasks.md、未コミット）
- 基準: HEAD `71f5156` と作業ツリー
- 前回の報告: `.sdd/reviews/agentic-doc-starter-foundation-tasks-sanity-r2.md`

## 結論

N1〜N6 はすべて解消した。修正に伴う新しい指摘は LOW 3 件で、CRITICAL・HIGH・MEDIUM はない。

## N1〜N6 の状態

| ID | 状態 | 決め手 |
|----|------|--------|
| N1 | 解消 | 14.4「`_Depends:_ 8.5, 9.2, 9.3, 14.1, 14.2`」、「services/doc の同じ下限（8.5 で設定済み）も `mise run gate` で効く」。8.5 から 14.4 への逆の依存はなく、循環しない |
| N2 | 解消 | plan.md 870 行「1 本目をロックの中で `threading.Event` により止め、放すまで 2 本目が完了しないことと、成功 1・409 が 1」。7.1 と一致。「台帳は 20 スレッドの同時追記でも検証する」は 4.2 と一致 |
| N3 | 解消 | plan.md 203 行「`locked(tenant_id, job_id) -> ContextManager[LockedJob]`」、204 行「`LockedJob.record_decision(decision)`」。5.2 の「`locked(tenant, job)` が返すハンドルの `record_decision`」と一致 |
| N4 | 解消 | 15.1「`ollama` と `mlx` で実行するコマンドは `services/api` の `pytest manual_tests --no-cov` である（…スタブした pytest で引数を確認する）」。変異「`--no-cov` を外す」は、引数の検査が赤になるので有効。`run.sh` は 15.1 の `_Boundary:_` にある |
| N5 | 解消 | 1.2「`pypdfium2`・`python-pptx`・`openpyxl`（dev。後の 2 つは 8.4 のテスト用文書の生成に使う）」。plan.md 633 行と 892 行、research.md 136〜137 行も一致 |
| N6 | 解消 | 12.1「検証と組み立ては呼び出し時に行い、環境変数がなくても import では例外にしない」。変異「モジュールの先頭で検証する」は、環境変数のない import のテストが赤になるので有効 |

## 新しい指摘（すべて LOW、注記）

### [LOW] R1 — `ollama` と `mlx` の実行コマンドが同じで、対象バックエンドの渡し方が決まっていない

- **Location**: tasks.md 523 行（15.1）、490 行（14.4）、530 行（15.2）
- **Issue**: 15.1 は両方の対象に同じコマンドを定めたが、どちらのバックエンドを試すかを pytest に伝える方法がない。
- **Evidence**: 15.1「`ollama` と `mlx` で実行するコマンドは `services/api` の `pytest manual_tests --no-cov` である」。15.2「MLX 版は同じ検証を `127.0.0.1:8080` に対して行い」。`run.sh` と `mise.toml` は、どちらも 15.2 の `_Boundary:_` にない。
- **影響**: 15.2 の担当者が境界の外の `run.sh` を直すことになる。見落とすと、`.env` のプロファイルが指すバックエンドの結果を `mlx` の結果として記録し得る。15.2 の完了条件が MLX の接続先を求めているので、そこで気づける。よって LOW とする。
- **Confidence**: medium
- **Fix**: 15.1 に「対象名を環境変数で pytest に渡す」と書き、スタブで確認する項目に加える。

### [LOW] R2 — `e2e` と `nfr` で `run.sh` が何を実行するかが書かれていない

- **Location**: tasks.md 523 行（15.1）、490 行（14.4）、plan.md 753 行
- **Issue**: 14.4 の修正で 4 つの `test:manual:*` がすべて `run.sh <target>` を呼ぶ形になったが、15.1 がコマンドを定めているのは `ollama` と `mlx` だけである。
- **Evidence**: 14.4「`scripts/manual/run.sh <target>` を呼ぶタスクとして定義され」。15.3 と 15.4 の `_Boundary:_` に `run.sh` はない。plan.md 753 行では `measure-nfr.sh` も「前提検査つきで起動する」とあり、`run.sh nfr` から呼ぶと前提検査と結果ファイルの記録が重なり得る。
- **Confidence**: medium
- **Fix**: 15.1 に、`e2e` は `apps/web` の `test:e2e`、`nfr` は `measure-nfr.sh` を呼ぶと書く。前提検査と結果の記録は `run.sh` 側に一本化すると明記する。

### [LOW] R3 — `runtime-env.ts` が import 時に検証しないことは、どのタスクも定めていない

- **Location**: tasks.md 291 行、376 行（12.1）
- **Issue**: 12.1 は import で例外にしないことを求めるが、`server-deps.ts` が読み込む `runtime-env.ts` の検証の時点は決まっていない。
- **Evidence**: 291 行は「Zod で検証し、必須値の欠落・不正 URL・`APP_ENV=dev` を拒否する」とだけ書く。`runtime-env.ts` は 12.1 の `_Boundary:_` にない。
- **影響**: 先のタスクが検証済みの値をモジュールの先頭で公開すると、12.1 は境界の外を直すことになる。拒否をテストする以上、関数として書かれる見込みが高い。
- **Confidence**: low
- **Fix**: 291 行に「検証は関数として公開し、import では行わない」と加える。

## 確認したこと

- **依存関係**: スクリプトで検査し、後の番号のタスクや存在しないタスクへの依存は 0 件。14.4 → 8.5、8.4 → 1.2、15.2 → 15.1 と 14.4 は届く。
- **14.4 と 15.1 の順序**: 14.4 は 15.1 より先に `run.sh` を呼ぶタスクを定義するが、`gate` と `ci` からは実行しないので、`run.sh` がない間も赤にならない。
- **`(P)` のない同一ファイルの重なり**（6.3/7.2、16.2/16.3）: 番号順に進めれば衝突しない。第 2 回の注記と同じ扱いで、判定に含めない。
- **追加する依存**:
  - `python-pptx` 1.0.2 と `openpyxl` 3.1.5 は PyPI に存在し、`services/doc/uv.lock` の版と一致する。
  - ライセンスはどちらも MIT。直接の依存は 4 件と 1 件で、research.md の記載どおり。
  - どちらも既に lock 済みなので、推移的依存は増えない。
  - `services/doc/pyproject.toml` は未変更で、反映は 1.2 が行う。
- **`uv lock --check`**（`services/doc`）: 問題なし。
- **`spec-refs.sh`**: 違反 0 件。

確認していないこと: 変異が赤になることは記述からの推論で、実行していない（実装がまだない）。`mise run ci` は実行していない。今回の修正は仕様文書だけで、コードは変わっていない。

Hallucination signal: forced: false

PASS
