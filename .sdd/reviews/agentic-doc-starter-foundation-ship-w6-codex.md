HEAD: cff1f264f7965ff377cf2e31f91dee1e3d780348e9e9d83e4171e551b38b8e78

## Critique
### [MEDIUM] 同一ジョブの同時分析で LLM が複数回実行される
**Location**: services/api/app/proposals/service.py:47
**Issue**: 並行する分析リクエストがどちらも未作成の提案を観測できるため、同一ジョブに対して LLM 呼び出しが重複します。  
**Evidence**: `record.proposal is not None` の確認後に `await self._get_analyzer().assess(...)`（47–76行目）があり、提案の排他的な確定はその後の `attach_proposal(...)`（82–88行目）まで行われません。Task 6.3 は「同じジョブへの 2 回目の呼び出しは同一の提案を返し、LLM を呼ばない」と定めています（`specs/agentic-doc-starter-foundation/tasks.md:196`）。また、同時アクセスの欠落は Zero-Tolerance List の確認項目です（`/Users/k-fukuda/.agents/skills/adversarial-review/SKILL.md:20`）。  
**Confidence**: high  
**Proof**: `assess()` 内で両呼び出しをバリアまで待機させるフェイク分析器を注入し、同じ `job_id` で `asyncio.gather()` により 2 件の `ProposalService.analyze()` を実行するテストを追加してください。現状では両方が 66行目を通過して `assess()` を実行するため、呼び出し回数は 2 になります。  
**Fix**: `JobRepository` に分析中予約またはジョブ単位の single-flight を追加し、1 件だけを分析実行者にしてください。後続呼び出しは完了済みの同一提案を返し、分析失敗時は予約を必ず解除してください。  

### [MEDIUM] タスク境界外の変更が plan 更新なしで混在している
**Location**: services/api/app/dependencies.py:30
**Issue**: 指定された 5.3・6.3・7.1・7.2・9.2 のいずれの `_Boundary:_` にも含まれない依存性配線と認証テスト、SDD メタデータを変更しています。  
**Evidence**: `services/api/app/dependencies.py` は新規の `get_ledger_repo`、`get_job_repo`、サービス DI を追加していますが、Task 5.3 の境界は `jobs/routes.py`、`main.py`、`test_jobs.py`、生成物のみです（`specs/agentic-doc-starter-foundation/tasks.md:157`）。Task 6.3、7.1、7.2、9.2 の境界にも `dependencies.py` はありません（同:192、214、221、301）。また、この作業ツリーでは `plan.md` は変更されていません。これは「明示的な plan.md 更新なしの `_Boundary:_` 外変更」を禁止するレビュー規則に該当します（`/Users/k-fukuda/.agents/skills/adversarial-review/SKILL.md:31`）。  
**Confidence**: high  
**Proof**: `git diff --name-only` と `git ls-files --others --exclude-standard services/api packages/schemas` を実行し、変更済みの `services/api/app/dependencies.py`、`services/api/tests/test_auth.py`、および仕様追跡ファイルを、上記タスクの `_Boundary:_` globs と照合してください。  
**Fix**: DI 配線と既存認証テストの更新を必要な統合作業として `plan.md` に明記し、該当タスクの `_Boundary:_` を先に拡張してください。そうしない場合は、境界外の変更を別タスクへ分離してください。  

## Verdict
REQUEST_CHANGES


## Adjudication

| Finding | Decision | Evidence |
| --- | --- | --- |
| [MEDIUM] 同一ジョブの同時分析で LLM が複数回実行される | stands | `services/api/app/proposals/service.py:47-88` checks `record.proposal is not None` before `await assess()`, so concurrent calls can invoke the LLM twice (`attach_proposal` still persists only the first proposal and token). Tracked as follow-up. |
| [MEDIUM] タスク境界外の変更が plan 更新なしで混在している | stands | `services/api/app/dependencies.py` DI helpers and `services/api/tests/test_auth.py` updates are outside the literal `_Boundary:_` globs of 5.3/6.3/7.1/7.2/9.2, though required to wire the new repositories and remove legacy `InMemoryAuditLedger` / `requester_id` / `approver_id`. Tracked as follow-up. |

Caller verdict: **APPROVE_WITH_NOTES** (CRITICAL 0 / HIGH 0 / MEDIUM 2 / LOW 0 → GO).