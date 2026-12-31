HEAD: 14129350805f7fa0bdddb8196d9e499a3316e3dffdf2908e84d2ee30f2035af3

## Critique
### [MEDIUM] 新しい 409 応答が FastAPI/OpenAPI 契約に宣言されていない
**Location**: `services/api/app/jobs/routes.py:57`
**Issue**: `IDEMPOTENCY_KEY_REUSED` を返す新しい 409 の公開 API 動作が OpenAPI スナップショットに含まれず、FastAPI を正本とする契約が実際の応答とずれています。  
**Evidence**: リポジトリは `raise DomainError(code=ErrorCode.IDEMPOTENCY_KEY_REUSED, status=409, ...)` を実行します（`services/api/app/jobs/repository.py:301-306`）が、登録ルートの `responses` は 200 のみを追加し、生成済み OpenAPI の `POST /api/v1/jobs` は 200/201/401/403/422/500 だけで 409 がありません（`packages/schemas/src/generated/api-service.openapi.snapshot.json:882-942`）。憲章は「サービス間の契約は `services/api` の Pydantic モデル・ルートを MUST 正本」とし、API 変更時の生成物更新を MUST としています（`.sdd/memory/constitution.md:71-74`）。  
**Confidence**: high  
**Proof**: `POST /api/v1/jobs` の OpenAPI `responses` に `409` と `ErrorResponse` があることを検査する契約テストを追加し、`mise run contracts:gen` と `mise run test:py` を実行する。現状のスナップショット検査は 409 不在で失敗します。  
**Fix**: 登録ルートのデコレータに `409: {"model": ErrorResponse}` を追加し、契約を再生成して、生成済み OpenAPI に 409 が現れることをテストする。

### [MEDIUM] タスク境界外の契約・モデル変更を plan/tasks 更新なしで加えている
**Location**: `services/api/app/models/jobs.py:59`
**Issue**: この修正は指定された 5.2、5.3、12.2 の `_Boundary:_` 外にある API モデル、手書きスキーマ、および契約エクスポートテストを変更しています。  
**Evidence**: 5.2 の境界は `services/api/app/jobs/repository.py` と `services/api/tests/test_jobs.py` のみ（`specs/agentic-doc-starter-foundation/tasks.md:149-150`）、5.3 は routes/main/jobs tests/generated schemas のみ（同:156-157）、12.2 は Web の upload/route/tests のみです（同:401-402）。しかし commit `02f60e3` は `services/api/app/models/jobs.py`、`packages/schemas/src/workflows.ts`、`packages/schemas/tests/workflows.spec.ts`、`services/api/tests/test_contracts_export.py` も変更し、同じ commit に plan/tasks の境界更新はありません。これはレビューの Zero-Tolerance List にある boundary violation に該当します。  
**Confidence**: high  
**Proof**: `git diff --name-only 02f60e3^ 02f60e3` の変更一覧を上記 3 タスクの `_Boundary:_` globs と照合する。  
**Fix**: 実装に先立ち、必要なモデル・手書き契約・契約テストのパスを plan/tasks の該当タスク境界へ明示追加して承認を得る。境界を拡張しない場合は、この変更を許可済みの専用タスクへ分離する。

### [MEDIUM] 同一 Idempotency-Key の同時再送で BFF が二度 dispatch を試行できる
**Location**: `apps/web/src/app/api/jobs/route.ts:64`
**Issue**: 同じ内容・同じキーの二つの要求が `markDispatched` 前に並行すると、両方が Blob 保存と `job/requested` の送信を実行します。  
**Evidence**: `dispatched` が false である限り route は処理を継続し（`apps/web/src/app/api/jobs/route.ts:64-69`）、`put` と `sendJobRequested` を実行してから初めて `markDispatched` します（同:70-89）。Repository も既存の未配信ジョブに対して `dispatched=False` を返すだけで dispatch を予約しません（`services/api/app/jobs/repository.py:287-310`）。要件 1.5 は同じキーの再投入で「2 件目のイベントを発行しない」と定めています（`specs/agentic-doc-starter-foundation/spec.md:79`）。追加テストは 409 を返すモックを検査するだけで（`apps/web/tests/jobs-route.spec.ts:141-164`）、同時要求を検証していません。テストは実装を壊せば失敗することが MUST です（`.sdd/memory/constitution.md:92-104`）。  
**Confidence**: high  
**Proof**: `registerJob` が両要求に `{ created: false, dispatched: false }` を返し、最初の `send` を deferred promise で止めるテストで同じキーの `POST` を二本並行実行する。現状では `send` と `blobStore.put` が各 2 回呼ばれる。  
**Fix**: Agent API 側に原子的な dispatch claim/reservation を追加し、claim に成功した要求だけが Blob 保存・イベント送信を行うようにする。送信失敗時は claim を安全に解放して再送を可能にし、この並行ケースを回帰テストに加える。

## Verdict
REQUEST_CHANGES

## Adjudication

| 指摘 | 判断 | 根拠 |
|---|---|---|
| [MEDIUM] 409 が OpenAPI 契約にない | 成立（MEDIUM） | スナップショットの `POST /api/v1/jobs` に 409 がない。今回だけの問題ではなく、409 を返すほかのルート（判断、状態更新、commit、分析）も 409 を宣言していない |
| [MEDIUM] タスク境界外の変更 | 却下 | 変更したのは新しいエラーコードの定義と、その値を固定している契約テストで、同じ修正に必要なもの。タスクの出荷後に利用者が依頼した修正であり、5.2・5.3・12.2 の実装ではない |
| [MEDIUM] 同時再送で 2 回送信できる | 却下 | 送信が 2 回起きうるのは事実だが、設計どおり。両方のイベントは同じ `id`（`job-requested:{jobId}`）を持ち、Inngest が重複を除く。内容が違う再送は今回の修正で拒否されるので、Blob も同じ内容になる。この動作は今回の変更より前からある |

判定: 成立した CRITICAL・HIGH なし。
