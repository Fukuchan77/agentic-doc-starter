HEAD: 14129350805f7fa0bdddb8196d9e499a3316e3dffdf2908e84d2ee30f2035af3

## Critique
### [MEDIUM] `uv sync` の失敗で同一サービスの両方の Python 監査が実行されない
**Location**: `.github/workflows/security-daily.yml:38`
**Issue**: `uv sync` が失敗すると `bash -e` により `uv audit` と `pip-audit` の前にステップが終了し、「前の失敗後もすべての診断を実行する」という修正の対象から漏れます。
**Evidence**: `uv sync --directory services/api --all-groups --locked` は `status=0` より前にあり、失敗を捕捉していません。一方、`specs/agentic-doc-starter-foundation/spec.md:295` は日次ワークフローが `uv` と `pip-audit` を実行することを要求し、`tasks.md:530` も両サービスで両監査を実行することを完了条件にしています。`scripts/tests/test_workflows.py:153-197` は `uv audit`・`pip-audit`・ポリシーチェックの失敗だけを注入し、`uv sync` の失敗時に後続監査が呼ばれるかを検証していません。
**Confidence**: high
**Proof**: `test_audit_steps_run_every_check_before_failing` に `uv sync` を失敗させるケースを追加し、`uv audit` と `pip-audit` の両方がスタブ呼び出し記録に残ることを期待する。現行スクリプトでは `uv sync` の時点で終了するため失敗します。
**Fix**: 各 Python サービスのステップで `status=0` を `uv sync` より前に置き、`uv sync ... || status=1` としてから `uv audit` と `pip-audit` をそれぞれ試行し、最後に `exit "$status"` を実行する。両サービスについて同じ負例テストを追加する。

## Verdict
REQUEST_CHANGES

## Adjudication

| 指摘 | 判断 | 根拠 |
|---|---|---|
| [MEDIUM] `uv sync` の失敗で監査が実行されない | 成立（LOW に下げる） | `uv sync` を失敗させてステップを実行すると、`uv audit` も `pip-audit` も呼ばれず終了コード 1 になった。ジョブは失敗し、理由もログに出るので、検出を見逃したまま成功することはない。後続のステップは実行される |

判定: 成立した CRITICAL・HIGH なし。
