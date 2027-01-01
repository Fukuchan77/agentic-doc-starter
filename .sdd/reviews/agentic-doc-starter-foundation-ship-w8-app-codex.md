HEAD: 4dd7604b404ca552ef0ed308c4ae3860cbf073c92d421f699f0a97bfbf628dab

## Critique
### [MEDIUM] 未配信ジョブの再送で別の証憑を同じジョブとして処理できる
**Location**: apps/web/src/app/api/jobs/route.ts:69
**Issue**: 同じ `Idempotency-Key` の初回配信失敗後に異なるファイル形式・内容で再送すると、既存ジョブ ID に対して再送側の Blob URI・ハッシュ・金額を使ったイベントを発行でき、最初に登録したジョブ内容と不整合になります。  
**Evidence**: `const effectiveBlobUri = documentBlobUri(caller.tenantId, effectiveJobId, upload.value.extension);` の後、`upload.value.bytes` を保存し、`documentSha256: sha256` と再送リクエストの金額をイベントへ渡しています（69–80行目）。一方、要件 1.5 は「同一起票者が既に使用した `Idempotency-Key` で再投入する」場合に最初の `job_id` を返すことを要求しています（`specs/agentic-doc-starter-foundation/spec.md:79`）。  
**Confidence**: high  
**Proof**: `registerJob()` が `{ job_id: JOB_ID, created: false, dispatched: false }` を返すようにモックし、同一キーで最初に `.pdf`、次に異なるバイト列の `.xlsx` を送るテストを追加する。現状では `blob://documents/.../${JOB_ID}/document.xlsx` と二回目の SHA-256 を含むイベントが発行される。  
**Fix**: 未配信レコードの再送には、登録済みジョブの Blob URI・SHA-256・金額を使用するよう登録 API の応答契約を拡張するか、同一キーで内容が異なる再送を明示的に拒否する。少なくとも再送リクエストの拡張子・バイト列・金額で既存ジョブの記録を置き換えないことをテストする。  

### [LOW] 遅延した状態照会が終端状態を古い状態へ巻き戻せる
**Location**: apps/web/src/components/job-status.tsx:63
**Issue**: 3 秒間隔の照会が重なった場合、後から開始した照会で `completed` を受け取って停止した後でも、先に開始した遅延応答が `queued` 等を反映してポーリングを再開できます。  
**Evidence**: `poll()` は `await fetchFn(...)` と `await response.json()` の後に停止状態を再確認せず `onUpdate(data)` を実行します（67–76行目）。`setIntervalFn` は前の `poll()` の完了を待たずに次の `poll()` を開始します（80–82行目）。要件 1.12 は状態表示画面を提供することを求めています（`specs/agentic-doc-starter-foundation/spec.md:86`）。  
**Confidence**: high  
**Proof**: 2 回の `fetchFn` を deferred Promise にして連続した interval callback を実行し、2 回目を `completed`、1 回目を `queued` として後から解決するテストを追加する。現状では `onUpdate` が `completed` の後に `queued` でも呼ばれ、コンポーネントが再度ポーリング対象になります。  
**Fix**: 照会を single-flight にし、各 `await` の後に `stopped` を再確認する。加えて、終端状態を受信した後は古い非終端応答で状態を更新しないようリクエスト世代番号または `AbortController` を導入する。  

### [LOW] 子プロセスの片方の起動失敗時にもう片方が残留する
**Location**: apps/worker/tests/integration/harness.ts:143
**Issue**: API または Document Service のどちらか一方だけが起動した後にもう片方が失敗すると、先に起動済みの子プロセスを停止せずに `startServices()` が reject します。  
**Evidence**: `startServices()` は `const [api, doc] = await Promise.all([...])` の成功後にしか `stopServices()` を返しません（143–155行目）。タスク 13.2 は `stopServices()` によって「両プロセスが終了する」ことを求めています（`specs/agentic-doc-starter-foundation/tasks.md:461`）。  
**Confidence**: high  
**Proof**: `spawnIntegrationServer()` をテスト可能に注入し、API 側のみ成功、Document Service 側を reject させるテストを追加する。失敗後に API 側 `ChildProcess.kill()` が呼ばれないことを確認できる。  
**Fix**: 起動済みプロセスを保持し、`Promise.all` の失敗時に `finally` または `Promise.allSettled` で成功済みプロセスへ `stopProcess()` を必ず実行してから例外を再送出する。  

## Verdict
REQUEST_CHANGES

## Adjudication

| 指摘 | 判断 | 根拠 |
|---|---|---|
| [MEDIUM] 未配信ジョブの再送で別の証憑を処理できる | 成立（MEDIUM） | `JobRepository.register` は同じキーの登録済みジョブを、内容を比べずに返す。`route.ts` は再送側のハッシュと金額でイベントを発行する。同じ起票者の同じキーに限られ、画面は送信ごとに新しいキーを作る |
| [LOW] 遅延した状態照会が終端状態を巻き戻せる | 成立（LOW） | `poll()` は応答を待った後に `stopped` を見直さない |
| [LOW] 片方の起動失敗時に子プロセスが残る | 成立（LOW） | `startServices()` は `Promise.all` の失敗時に停止処理をしない。結合テストだけに影響する |

判定: CRITICAL・HIGH なし。3 件はフォローアップとし、出荷は止めない。
