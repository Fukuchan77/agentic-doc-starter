# Act Phase — agentic-doc-starter-foundation

## Check Phase Summary

縦串の機能、ガバナンスの強制、性能の目標は満たし、gate、実 Ollama、実 MLX、実ブラウザの E2E、非機能計測、CodeQL が成功した。MLX では、実モデルで動かして初めて 2 件の不具合が見つかった。日次診断、先行検証、Linux / WSL2 は実環境で未確認。途中で、証跡のない GO の取り消しと、同じ検査の繰り返しの修正があった。

## Outcome

Partial。機能は完成し、未確認の環境と、進め方の課題が残る。

## Success Pattern OR Mistake Record

両方を残した。

### Pattern 1: 壊して確かめる

- **Problem**: gate とカバレッジが良好でも、テストが主張を守っていないことがある
- **Solution**: 主張ごとに実装を壊し、テストの失敗を確かめる
- **Implementation**: タスク作成時に壊し方を決め、実装後に 1 か所ずつ壊して結果を記録する
- **Benefits**: テストの抜けを、出荷の前に具体的に示せる
- **Evidence**: 187 件中 37 件の未検出を見つけ、補強した（`do.md` の 22:00 と 22:41 の記録）
- Saved to: `.sdd/patterns/prove-tests-by-breaking-code.md`

### Pattern 2: ローカルモデルは応答で確かめる

- **Problem**: モデルの一覧では、動くかどうかが分からない。フェイクモデルでは、実モデルの形式の崩れが分からない
- **Solution**: 1 トークンを生成させて準備を判定し、構造化出力は実モデルで確かめる
- **Implementation**: 許可リストと照合してから補完を要求する。空きメモリはその前に測る。続けて実行するときは、モデルに触れずに空きが戻るのを待つ
- **Benefits**: 誤った `NOT_RUN` をなくし、`manual_review` に隠れる失敗を見つけられる
- **Evidence**: MLX の疎通テストが FAIL から PASS になった。修正のコミットで 3 回連続成功（各 4 件、32〜38 秒）
- Saved to: `.sdd/patterns/probe-local-model-with-a-completion.md`

### Mistake Record

- **What happened**: 証跡のない GO、計測しない PASS、一度も動いていない CI を、完了として扱った
- **Root cause**: 代わりの指標を、確かめたい事実そのものとして扱った
- **Impact**: 出荷判定のやり直し。画面から承認できない状態が完了と記録された
- **Prevention**: 出荷判定の前の確認項目を定めた
- Saved to: `.sdd/mistakes/agentic-doc-starter-foundation-2027-01-01.md`

## Learnings → Rules Mapping

「反映済み」と書いた行以外は候補で、まだ反映していない。

| 学び | 反映先の候補 |
|---|---|
| まとめて実装したときに、壊して確かめる手順が抜けた | `/sdd-ship`: タスクごとの証跡がなければ GO を出さない |
| ワークフローの構造テストは、動くことを保証しない | `.sdd/steering/tech.md`: 変更したワークフローは GitHub 上の実行結果で確認する |
| PR の向き先によって、CodeQL が動かない | `codeql.yml`: `pull_request` のブランチ制限を外す |
| 固定したコミットの実在を、テストが調べない | CI: Actions の参照先を API で確かめる。ネットワークが要るので gate には入れない |
| ブラウザでしか分からない不具合があった | `.sdd/steering/tech.md`: 画面を変えたら `mise run test:manual:e2e` を実行する |
| モデルの一覧は、モデルが動くことを示さない | 反映済み（`preflight.sh` と `conftest.py`） |
| 長い思考の後、MLX のツール呼び出しが崩れる | 反映済み（`factory.py` と `docs/macos-mlx.md`） |
| MLX の事前確認は、自分の 1 トークン要求でモデルを読み込ませ、直後の再実行を `NOT_RUN` にする | `preflight.sh`: 空きメモリの回復を一定時間待つ。`docs/macos-mlx.md`: 続けて実行するときは 1 分ほど空ける |
| 文字列の検査を境界にすると、修正が終わらない | 反映済み（`AGENTS.md` の `forbid-model-ids.sh` の説明） |

## Process Improvements

- 検査やガードは、検出しない範囲も要件に書いてから作る
- `main` 向けの PR を早い段階で下書きとして開き、`main` を対象にするワークフローを最初から動かす
- 手動テストを後から実行したら、その場で `do.md` に転記する
- 実装の開始時に `pdca/plan.md` を作り、期待値を残す
- 対応すると書いたバックエンドは、実モデルで 1 回動かすまで「未確認」と書く
- 手動テストは修正をコミットした後に実行し、結果とコミットを対応させる

## Next Actions

| # | 内容 | 担当 |
|---|---|---|
| 1 | MLX の修正 2 コミットとこの記録を push し、PR #11 の検査結果を確認して、本文の MLX の記述を更新する | 利用者の承認後、エージェント |
| 2 | マージ後、`security-daily.yml` と `prerelease-lane.yml` を手動で起動し、結果を確認する | 利用者の承認後、エージェント |
| 3 | MLX の事前確認に、空きメモリの回復を待つ処理を入れるか決める。MLX での E2E と NFR 計測は必要になったときに行う | 利用者 |
| 4 | Linux / WSL2 で全サービスと E2E を動かす。できなければ、未確認であることを `docs/known-limitations.md` に書く | 利用者 |
| 5 | CVE-2026-137940 の監査除外を 2027-01-20 までに再評価する | 利用者 |
| 6 | 次の spec で、ジョブ、台帳、消費済みトークンの永続化と、判断イベントの再送を扱う | 利用者 |
| 7 | 1〜4 の扱いが決まったら `/sdd-archive agentic-doc-starter-foundation` を実行する | 利用者 |
