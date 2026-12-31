# Task-graph sanity review: agentic-doc-starter-foundation

対象: `specs/agentic-doc-starter-foundation/tasks.md`（作業ツリーの未コミット版、HEAD 71f5156）。spec.md・plan.md・憲章・現行コードと照合した。
件数: CRITICAL 0 / HIGH 10 / MEDIUM 13 / LOW 9。依存の有無は、葉タスクの `_Depends:_` の推移閉包をスクリプトで計算して確認した。

## HIGH

### F1. HTML は証憑座標が出ず、受理したジョブが必ず失敗する（spec / plan の欠落）
- **Tasks**: 8.2, 8.3, 8.4, 10.1, 12.2, 12.4, 16.2（spec 1.1・3.1・3.2、plan C7・C8・P14）
- **Evidence**: spec 3.1「許可形式の有効なファイル…各チャンクの…証憑座標…を返す」、3.2「`.pdf` `.pptx` `.xlsx` `.html`」。research.md:64「PDF・HTML・PPTX・XLSX は `ProvenanceItem` を作る」は grep だけが根拠。リポジトリの `build_document_converter` と `DoclingDocumentParser` で最小の HTML を解析すると、全チャンクで `prov` が `[]`、`doc.pages` も `{}` だった。同じ手順で XLSX と PPTX は bbox とページ寸法を返した。Docling の HTML は `render_page`（既定 False、「Render HTML in a headless browser」）を有効にしたときだけ座標を作る。
- **Why**: HTML は受理後に必ず `EVIDENCE_UNAVAILABLE` になる。P14 で DOCX・CSV を外した理由と同じ状態（prior: DOCX/CSV は許可形式から除外して解決）。8.4 はフェイクパーサ、13.x は pypdfium2 と PDF だけなので、どのテストも検出しない。
- **Fix**: 利用者の判断が要る。(a) HTML を spec 1.1・3.2、plan、タスクの許可リストと既知の制限から外す（最小）。(b) ヘッドレスブラウザ依存を plan に加えて `render_page` を使う。どちらでも、8.4 に実 Docling バックエンド（PPTX・XLSX はモデル不要）で座標が 1 件以上出るテストを加える。
- **Confidence**: high

### F2. 13.4 の「再試行の回復」は、採用したテストエンジンでは観測できない
- **Tasks**: 13.4（13.2 の障害注入も関係）
- **Evidence**: 13.4「2 回以内の 5xx なら成功して `completed`（再試行の回復）」「5xx を再試行上限を超えて返すと」。plan Testing Strategy「テストエンジンは再試行を再現しないため…」、research.md:45「再試行を再現しない（1 回の失敗で確定）」。
- **Why**: 1 回目の 5xx で失敗が確定するので、このとおりのテストは通らない。通すには Worker 側に独自の再試行を足すことになり、plan にない振る舞いが入る。
- **Fix**: 回復の主張と mutation を 13.4 から外し、「5xx 1 回で例外 → `STEP_RETRIES_EXHAUSTED`」に書き換える。再試行回数は 11.4 の `retries: 3` で押さえ、実際の回復を確かめるなら Dev Server を使う手動テスト（15.3）へ移す。
- **Confidence**: high（エンジンの挙動は plan と research の記述による。未導入のため実行はしていない）

### F3. 同時実行の mutation（ロックを外す）ではテストが赤にならない
- **Tasks**: 4.2, 5.2, 7.1
- **Evidence**: 4.2「同時追記で分岐しない → 直前ハッシュの読み取りと追加をロック外に出す」、5.2「同時 commit → `commit` のロックを外す」、7.1「原子性 → ロックを外す」「期限切れとの排他 → `decide` が `locked` を使わない」。現行の `InMemoryAuditLedger` はロックがなく、mutation 後と同じ状態にある。これに 20 スレッド + `threading.Barrier` の追記と同一トークン判断を各 1,000 回 × 3 実行したところ、連鎖の分岐 0 回、二重成功 0 回だった（GIL 有効の 3.14）。
- **Why**: ロックがない実装でも合格するので、トークンの単回消費（6.6）、連鎖の分岐防止（7.6）、commit の高々 1 回（2.14）、期限切れとの排他が証明されない。
- **Fix**: 競合区間で確実に切り替わるテストにする。例: ハッシュ計算・台帳 `append`・時計をフェイクに差し替え、1 本目を `Event` で区間内に止めたまま 2 本目を走らせる。4.2・5.2・7.1 の Done when に、この止め方を書く。
- **Confidence**: high

### F4. 2.2 の後、`app.main` の import が `ACCESS_GUARD` 未設定で失敗し、契約出力と開発サーバーが壊れる
- **Tasks**: 2.2, 3.2, 14.3
- **Evidence**: `services/api/app/main.py:129` `app = create_app()`。2.2「`local` で `ACCESS_GUARD` 未設定のとき、`create_app()` が `StartupConfigurationError` を送出する」。`export_contracts.py:9` は `from app.main import create_app`。3.2「環境変数（`APP_ENV=production`…）を変えても出力が変わらない」だが、Boundary は `export_contracts.py` とテストだけ。`.env.example` に `ACCESS_GUARD` が入るのは 14.3。
- **Why**: 固定設定を渡しても、その前の import で例外になる。2.2 以降、`.env` のない GitHub CI の `sync-contracts.sh` が失敗し、3.2 は自分の Boundary 内で完了できない。`dev:api` も 14.3 まで既定手順で起動しない。
- **Fix**: 2.2 の Done when に「`app.main` の import だけではアプリを組み立てない」を加える。`uvicorn --factory app.main:create_app` にするなら Boundary に `mise.toml` を足す。`.env.example` の `ACCESS_GUARD` 行も 2.2 に移す。3.2 のテストは `APP_ENV=production` の別プロセスで実行する。
- **Confidence**: high

### F5. API モデル・ルートを変えるタスクの Boundary に生成物がない
- **Tasks**: 2.2, 3.1, 5.3, 6.3, 7.2（生成は 9.2 のみ）
- **Evidence**: `packages/schemas/src/generated/` を Boundary に持つ葉タスクは 9.2 だけ。憲章 4「再生成した `packages/schemas/src/generated/` を同じ変更で MUST commit する」。`ci.yml` の `contracts-and-policy` は `git diff --exit-code packages/schemas/src/generated` を必須で実行し、スナップショットは既にコミット済み。
- **Why**: 2.2 または 3.1 から 9.2 まで契約ずれが続き、その間のコミットは憲章の MUST に反する。`mise run ci` にはこの検査がないため、ローカルは緑のまま GitHub の CI Gate が赤になる。
- **Fix**: 上の 5 タスクの Boundary に `packages/schemas/src/generated/` を加え、Done when に「`mise run contracts:gen` 後の差分を同じ変更に含める」を書く。9.2 は契約ずれテストの強化に絞る。
- **Confidence**: high

### F6. 5.1・5.2・7.1 が 2.2 の成果物を使うのに、2.2 に依存していない
- **Tasks**: 5.1, 5.2, 7.1
- **Evidence**: 5.1 `_Depends:_ 3.1`、5.2 `5.1, 4.2`、7.1 `4.2, 5.2`。推移閉包にも 2.2 は入らない。5.1・5.2・7.1 は 409 などの `DomainError`（2.2 の `app/errors.py`）を送出する。5.2 は「`requester_id` を `RequestContext` の `actor_id` から記録」、7.1 は `pending(ctx)` で、`RequestContext` は 2.2 の `app/auth/`。
- **Why**: 5.1 は (P) で、3.1 の完了直後に着手できる扱いになる。その時点で `app/errors.py` がなく、別の例外型を作るか、Boundary 外を触ることになる。
- **Fix**: 5.1 の `_Depends:_` を `3.1, 2.2` にする（5.2 と 7.1 は推移的に満たされる）。
- **Confidence**: high

### F7. 9.3 の `runtime-env.ts` に依存するタスクが 1 つもなく、12.1 は 10.2 にも依存していない
- **Tasks**: 11.2, 12.1（9.3, 10.2）
- **Evidence**: 11.2「`createWorkflowDeps(env)` が実 HTTP クライアント・Azure Blob・時計を環境から組み立てる」は `_Depends:_ 11.1, 10.2`。12.1 は `lib/server-deps.ts`（plan「クライアント・Blob・Inngest 送信を組み立て」）を持ち `_Depends:_ 9.1, 10.1`。どちらの閉包にも 9.3 はなく、12.1 には Agent API クライアントを作る 10.2 もない。12.2 は 10.2 に依存するが、Boundary に `server-deps.ts` がない。
- **Why**: 環境変数の検証がない状態で着手でき、`process.env` の直接参照や重複した検証が入る。12.1 は存在しない `createAgentApiClient` を import することになる。
- **Fix**: 11.2 に 9.3 を加える。12.1 を `9.1, 9.3, 10.2` にする。
- **Confidence**: high

### F8. `@starter/service-clients` の `test` スクリプトを、どのタスクも定義していない
- **Tasks**: 1.2, 10.1, 10.2
- **Evidence**: 1.2 は同パッケージの exports・依存と「`typecheck` は no-op」だけを決め、`test` に触れない。10.1 と 10.2 の Boundary に `packages/service-clients/package.json` がない。`test:ts` は `pnpm -r run test`。
- **Why**: `test` がなければ 10.x のテストは `test:ts` でも CI でも実行されず、緑に見える。`vitest run` を入れると、テストのない 1.2 の時点で `test:ts` が赤になる。
- **Fix**: 1.2 で `"test": "vitest run --passWithNoTests"` を定義する。10.1 の Boundary に `package.json` を加え、フラグを外すことを Done when に書く。
- **Confidence**: high

### F9. 14.5 の「すべてのワークフロー」の検査は、14.6 が終わるまで赤になる
- **Tasks**: 14.5, 14.6
- **Evidence**: 14.5「すべてのワークフローが `permissions: contents: read` を既定とし」「すべての `uses:` が 40 文字の…SHA で固定」を `test_workflows.py` で検査するが、Boundary に `security-daily.yml` がない（14.6 が持つ）。同ファイルは現在 `uses: jdx/mise-action@v2`、`gitleaks/gitleaks-action@v2`、ワークフロー単位の `security-events: write` を含む。
- **Why**: 14.4 で `test:scripts` が `gate` に入っているため、14.5 の完了時に `mise run gate` が赤になる。「Every task leaves the existing checks green」に反する。
- **Fix**: `security-daily.yml` の SHA 固定と権限のジョブ単位化を 14.5 に移し、Boundary に加える。14.6 は診断項目の追加だけにする。
- **Confidence**: high

### F10. Vitest のスキップ 0 検査を `test:ts` につなぐ主張がない
- **Tasks**: 14.4（14.5）
- **Evidence**: 14.4 の主張は `assert-no-skipped-tests.mjs` 単体の終了コードだけで、`test:ts` が JSON レポートを出してこれを呼ぶことは書かれていない。mutation も「`numPendingTests` の検査を外す」とスクリプト内部だけ。憲章 6「CI 必須のテストはスキップ数 0 で MUST 完了」。
- **Why**: スクリプトがどこからも呼ばれなくても 14.4 は完了でき、TS の単体テストの `it.skip` が gate を通る。14.5 がスキップ 0 を求めるのは `integration` ジョブだけ。
- **Fix**: 14.4 に「一時的な `it.skip` を置くと `mise run test:ts` が終了コード 1」を加え、mutation を「`test:ts` からスクリプトの呼び出しを外す」にする。14.5 の `ts-checks` も同じタスクを呼ぶと明記する。
- **Confidence**: high

## MEDIUM

### F11. 10.2 の型検査の主張は、その時点で実行する検査がない
- **Tasks**: 1.2, 10.2
- **Evidence**: 1.2「`typecheck` は no-op」。10.2「`as` による未検査キャストがない（Biome と型検査が通る）」、Prove「`satisfies` を外して型を `unknown` にする（型検査が失敗することを確認する）」。10.2 の時点で `agent-api.ts` を import する利用側はない（11.2 と 12.x が最初）。
- **Why**: 生成型との結び付け（8.8）が 10.2 で証明されない。`satisfies` を外す変更は検査自体を消すもので、型エラーを起こさない。
- **Fix**: `packages/service-clients/tsconfig.json` を plan の表と 1.2 に加え、`typecheck` を `tsc --noEmit` にする。mutation は「応答スキーマの 1 項目の型を変える → 型検査が失敗」にする。
- **Confidence**: high

### F12. 9.2 が 6.3 に依存していない
- **Tasks**: 9.2, 6.3
- **Evidence**: 9.2 `_Depends:_ 9.1, 7.2, 3.2`。閉包に 6.3 はない。6.3 は `/api/v1/proposals/analyze` を新しいルートに置き換える。
- **Why**: 6.3 が後になると、9.2 でコミットした生成物が古くなり、10.2 の `analyze` クライアントが置き換え前の契約に結び付く。
- **Fix**: 9.2 の `_Depends:_` に 6.3 を加える。
- **Confidence**: high

### F13. 14.4 の依存と `guard:policy` の中身が足りない
- **Tasks**: 14.4, 14.5
- **Evidence**: 14.4 `_Depends:_ 14.1, 14.2, 9.2`。Done when は「Worker のワークフローと Web の業務ロジックは `thresholds.branches: 80`」（11.1 と 12.3 の成果物）を含む。`check-allowlist-sync` は 14.5 の CI ジョブだけに現れ、14.4 の `guard:policy` にはない。14.4 と 14.5 の閉包に 9.3 はない。
- **Why**: 11.1・12.3 より前に着手すると完了条件を満たせない。`gate` が許可リストのずれを検出せず、「ローカルと CI で同じ検査」（憲章 10、spec 9.6）に反する。
- **Fix**: `_Depends:_` に `9.3, 11.4, 12.3` を加える。Done when に「`guard:policy` が `check-allowlist-sync.py` を実行する」、Prove に「呼び出しを外す」を加える。
- **Confidence**: high

### F14. 判断の記録とトークン消費を行うリポジトリ操作が定義されていない
- **Tasks**: 5.2, 7.1
- **Evidence**: 5.2 の題名に「判断の記録」とあるが、Done when にその操作がない。plan C2 の Protocol も `register`・`get`・`mark_dispatched`・`transition`・`attach_proposal`・`list_awaiting`・`commit`・`locked` だけ。7.1 は「ジョブに判断…を記録する」が、Boundary は `approvals.py` とテストだけ。
- **Why**: 7.1 は Boundary 外の `repository.py` を変えるか、`JobRecord` を直接書き換えることになる。`locked` は再入不可の `threading.Lock` なので、その中で通常のメソッドを呼ぶとデッドロックする。
- **Fix**: 5.2 に「`locked` の中で判断を記録する操作（`approver_id`・`decision`・`comment`・`ledger_hash`・`recorded_at`、2 回目は拒否、再ロックしない）」を加え、plan C2 にも 1 行足す。
- **Confidence**: high

### F15. `completed` を承認なしの状態更新で設定でき、commit が `completed` にする主張もない
- **Tasks**: 5.1, 5.2, 5.3
- **Evidence**: 5.1 は `awaiting_approval→completed` を許可遷移とする。5.3 の `POST /status` は遷移表だけで判定し、台帳を見るのは `/commit` だけ。5.2 と 5.3 の commit の主張は `created` と `committed_at` だけ。plan の遷移図は「completed: commit（台帳に approved）」「rejected: workflow（台帳に rejected…）」。
- **Why**: `workflow` ロールで `status=completed` を送ると、台帳に承認がなくても完了になる（spec 2.12 の趣旨に反する）。commit が状態を変えない欠陥も 13.3 まで検出されない。
- **Fix**: 5.3 に「`/status` の `completed` は 409（`/commit` だけが設定）」「`rejected` は台帳に `rejected` がなければ 409」「commit 後の `GET` は `completed`」と、それぞれの mutation を加える。
- **Confidence**: high

### F16. 期限切れ 409 後の再確認と `LEDGER_ENTRY_MISSING` の、ワークフローへの配線が未検証
- **Tasks**: 11.3, 11.4, 13.4
- **Evidence**: 11.3 は「`expired` 遷移が 409…台帳を再確認して…進む判断を返す」を純関数として検証する。11.4 の Done when は承認・却下・期限切れの 3 経路だけで、11.4 の Requirements に 2.9 がなく、13.3・13.4 にもこの 2 経路がない。
- **Why**: 本体が 409 を例外として扱い、承認済みのジョブを `failed` にする欠陥が全テストを通る。
- **Fix**: 11.4 に「`mark-expired` が 409 で台帳に `approved` → `commit`」「イベントあり・台帳なし → `mark-failed`（`LEDGER_ENTRY_MISSING`）、commit なし」と mutation を加え、Requirements に 2.9 を足す。
- **Confidence**: high

### F17. OOXML の判定が「ZIP」でよいと読め、形式の取り違えを通す
- **Tasks**: 8.2
- **Evidence**: 8.2「`.pptx`/`.xlsx` は OOXML（ZIP）の判定を通り」。不一致の例は PDF↔ZIP と HTML だけ。spec 3.3 は「判定した形式が拡張子と一致しない → 415」。lock 済みの `filetype` は xlsx・pptx・単なる zip を別の MIME と判定した（実行して確認）。
- **Why**: ZIP の先頭バイトだけを見る実装でも合格し、`.xlsx` に改名した DOCX や任意の ZIP が解析に渡る。
- **Fix**: 「`.xlsx` の中身が PPTX・DOCX・単なる ZIP なら 415」を加え、mutation を「ZIP なら受理する」にする。
- **Confidence**: high

### F18. 12.4 の「3 秒ごとの再取得」は、静的マークアップでは検証できない
- **Tasks**: 12.4, 15.3
- **Evidence**: 12.4「状態画面は 3 秒ごとに再取得し」、Prove「3 秒ごとの再取得 → 間隔を外す」。同じタスクが「すべてのコンポーネントの検査は `react-dom/server` の静的マークアップ」と定める。
- **Why**: サーバー描画では effect もタイマーも動かず、間隔を外してもテストは緑のまま。「送信成功後は `/jobs/{jobId}` へ遷移」も同じ理由で観測できず、mutation もない。
- **Fix**: 再取得を副作用のない関数（`fetch` とタイマーを注入）に切り出して Vitest の fake timers で検証する。遷移は `deferred to 15.3` とし、15.3 の Prove に `(from 12.4)` を加える。
- **Confidence**: high

### F19. 15.3 と 15.4 に、PDF の入手元と計測対象の実装への依存がない
- **Tasks**: 15.3, 15.4
- **Evidence**: 15.3「…の PDF を投入し」、15.4「合成 PDF（3 ページ）で parse から承認待ち到達まで」。PDF 生成は 13.2 の `apps/worker/tests/integration/fixtures/make-pdf.ts` だけで、両タスクの閉包に 13.2 はなく、Boundary にも fixture がない。15.4 は Web・Worker・Docker を計測するのに `_Depends:_ 15.1, 7.2, 14.4` で、11.4・12.x・14.3 を含まない。
- **Why**: 着手時に入力ファイルも計測対象もそろわず、Boundary 外の追加が必要になる。
- **Fix**: 15.3 に 13.2 を加える。15.4 に `11.4, 12.3, 13.2, 14.3` を加え、`make-pdf.ts` を CLI から呼ぶことを明記する。
- **Confidence**: high

### F20. `prerelease-lane` は、1.2 と pyproject の版制約のままでは実行できない
- **Tasks**: 1.2, 14.6
- **Evidence**: 1.2「`engineStrict: true`」「`engines.node` が `>=26.15.1 <27.0.0` のまま」。両 `pyproject.toml` は `requires-python = ">=3.14,<3.15"`。14.6「Node 27 と Python 3.15 の lint・test を実行し」。検査は YAML の構造だけ。
- **Why**: pnpm の導入と `uv sync` が版の不一致で止まり、毎週失敗する。`test_workflows.py` は緑のままなので 13.8 が形だけになる。
- **Fix**: 14.6 に、このワークフロー内だけで制約を緩める方法（engine strict の無効化、`requires-python` を CI 内で一時的に書き換えて再ロック）を書き、手動起動で 1 回実行した結果を Done when に加える。
- **Confidence**: medium（実行はしていない）

### F21. カバレッジ下限を `pyproject.toml` に置くと、手動テストが成功しても失敗扱いになる
- **Tasks**: 2.1, 15.2
- **Evidence**: 2.1「`--cov-fail-under=80`…が `pyproject.toml` にあり」。15.2 は同じプロジェクトで `pytest services/api/manual_tests` を実行する。現在のブランチ込みカバレッジは全テストで 79%（計測値）。
- **Why**: 手動テストだけでは 80% に届かず、全件成功でも終了コードが非 0 になり、`run.sh` が `FAIL` を記録する。AGENTS.md の単体実行コマンドも同様。15.2 には、`manual_tests` 用の Ruff 除外（S101 など）も要る。
- **Fix**: 15.2 の実行コマンドを `--no-cov` 付きと定め、Done when に「全件成功で終了コード 0」を加える。`pyproject.toml` の Ruff 例外に `manual_tests/**` を足す。
- **Confidence**: high

### F22. `staging` で 404 を返す主張と、モジュール読み込み時の例外が両立しにくい
- **Tasks**: 12.1
- **Evidence**: 12.1「`APP_ENV` が `local` 以外のときモジュール読み込みで例外」と「`POST /api/dev/identity` は…`staging` では 404」。
- **Why**: ルートが `identity.ts` を静的に import すると、404 の前に例外で 500 になる。
- **Fix**: `identity.ts` の検査を `currentCaller` の呼び出し時に行うか、ルートは `identity.ts` を import せず `APP_ENV` を先に見ると明記する。
- **Confidence**: medium

### F23. 1〜3 時間に収まらない葉タスクがある
- **Tasks**: 2.2, 8.4, 12.1, 12.4, 14.4, 16.4
- **Evidence**: 2.2 は認証・エラー・アプリ組み立て・契約・no-store・既存テストの書き換えで mutation 13 件。8.4 はパーサ・変換器の共有・同時実行・エンドポイントで 14 件。12.1 は 13 ファイル、12.4 は 4 画面と 3 部品。14.4 は `gate`・スキップ検査・リント設定・手動タスク定義。16.4 は 7 ファイル。規則は「Each sub-task is 1-3 hours of focused work」。
- **Why**: レビュー単位が大きくなり、途中で失敗したときの切り分けが難しい。
- **Fix**: 最低限の分割: 2.2 → エラー応答と no-store / ガードと `create_app`、8.4 → パーサと座標 / 実行時基盤とエンドポイント、12.1 → ヘッダーと `proxy.ts` / 識別と共通ヘルパー、12.4 → 起票と状態 / 承認一覧と識別。
- **Confidence**: medium

## LOW

- **F24** (9.3, 14.1〜14.6): `scripts/tests/` の実行環境が 14.4 まで決まっておらず、`docker-compose.yml` やワークフローを読む PyYAML は `uv.lock` に推移的依存としてあるだけで、plan に記載がない。Fix: 1.2 で `services/api` の dev 依存に `pyyaml` を加え（Boundary に `pyproject.toml` と `uv.lock`）、`test:scripts` もそこで定義する。Confidence: high
- **F25** (6.2, 13.1): 「`CHAT_REQUEST_TIMEOUT`（テストでは 0.2 秒）」「1 秒」は、`settings.py:37` の `Field(default=180, ge=10, le=600)` では設定できない。Fix: 分析器の引数 `timeout_seconds` に渡すと書く。Confidence: high
- **F26** (8.1, 8.4): `CHUNK_STRATEGY=hierarchical` では `HierarchicalChunker()` にトークン上限がなく、spec 3.10 を満たさない。Fix: 8.1 で `hybrid` のみ受理するか、上限を適用する。Confidence: high
- **F27** (9.2): 「生成物にヘッダーコメント（手編集禁止）がある」は JSON の 2 ファイルでは不可能。Fix: `api-service.ts` に限る。Confidence: high
- **F28** (6.3): 「登録時の申告値と異なる場合は 422」は plan の C3 と Interfaces にない。Fix: plan に 1 行足し、`"100"` と `"100.00"` を等しいと扱うか決める。Confidence: high
- **F29** (10.2, 12.3): クライアントの `INVALID_RESPONSE` は `ErrorCodeSchema` の 17 値になく、BFF での変換先も未定。Fix: 12.x で 502 `UPSTREAM_UNAVAILABLE` に変換すると書く。Confidence: high
- **F30** (15.1, 17.2): 前提検査の対象名は `llm-ollama`・`llm-mlx`、mise タスクは `test:manual:ollama`・`:mlx`。17.2 の `mise run test:manual:<target>` は存在しない名前になる。`nfr` の前提検査の対象名もない。Fix: 名前をそろえる。Confidence: high
- **F31** (6.3, 7.1): 「ログ出力に現れない」に対応する mutation は、例外メッセージ・`repr`・応答だけ。`==` への変更も振る舞いでは検出できない。Fix: `caplog` の検査と「トークンをログに出す」mutation を加え、`compare_digest` は呼び出しを spy で確認する。Confidence: medium
- **F32** (14.6): Trivy の「イメージ」の対象が不明（リポジトリに Dockerfile がない）。Fix: `docker-compose.yml` の 4 イメージと明記する。Confidence: medium

## 確認して問題がなかった点

- 4.1 の固定ハッシュ 2 件は、再計算した値と一致した。
- `ErrorCode` 13 値、`FailureCode` 8 値、Web 追加後の 17 値は plan と一致する。
- Docker の `mem_limit` 合計 1344 MiB、入力予算 6144、周回数 168 は計算と一致する。
- `spec-refs.sh` の現在の出力は 0 件。

## Verdict

F1 は spec.md 1.1・3.2 の許可形式か、plan.md の依存を変えないと解消できない。F2〜F32 は tasks.md の修正（F11・F14・F28 は plan.md への 1 行追記を伴う）で解消できる。

RETURN_TO_DESIGN
