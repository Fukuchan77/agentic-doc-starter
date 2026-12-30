<!--
SYNC IMPACT REPORT
Version Change: (none) → 1.0.0
Modified Principles:
  - (initial ratification; no prior principles)
Added Sections:
  - Core Principles 1–10
  - Additional Constraints
  - Governance
Removed Sections:
  - (none)
Templates Status:
  ✅ AGENTS.md - pointer to this constitution added under Conventions
  ✅ README.md - no change needed (no governance content yet; README update is feature work)
  ✅ ~/.claude/sdd/templates/constitution.md - checked, headings preserved, no mismatch
  ✅ ~/.claude/skills/constitution-compliance - checked, reads MUST principles at runtime, no mismatch
Deferred Items:
  - Enforcement gap: principle 6 requires 80% branch coverage, but no `fail_under` (pytest)
    or vitest coverage threshold exists yet. To be wired into the gate by feature work.
  - Enforcement gap: principle 10 names `mise run gate`; until that task exists, `mise run ci`
    is the gate.
-->

# agentic-doc-starter Constitution

<!--
本憲章はリポジトリのすべての作業（人・エージェント）を拘束する。各原則は検査可能な規則として書き、
可能な限りコードと CI で機械的に強制する。
-->

## Core Principles

### 1. 欧米・日本オリジン限定

- 採用するランタイム、フレームワーク、ミドルウェア、OCR エンジン、ローカル／クラウド LLM、
  Embedding モデルは、欧米（米国・欧州・英国・カナダ等）または日本で開発・維持されているものに
  MUST 限る。
- 中国・ロシア等で開発・管理されるモデル・ライブラリ（例: `qwen`, `deepseek`, `glm`, `bge`,
  `rapidocr`, `paddleocr`）は MUST NOT 使用する。Docling の auto-OCR は MUST NOT 有効化する。
  OCR は `tesseract` / `ocrmac` のみ。
- モデル許可リストは次の 3 箇所で MUST 同期させる: `packages/config/src/model-allowlist.ts`、
  `services/api/app/config/settings.py`、`services/doc/app/config.py`。モデル ID リテラルを
  これら以外（テストを除く）に MUST NOT 書かない。
- `scripts/forbid-model-ids.sh` と `scripts/check-origin-policy.py` は MUST CI で失敗させる。
  Settings validator の拒否を回避するコードは MUST NOT 書かない。
- 理由: サプライチェーン・地政学リスクを、人の注意ではなく機械的な検査で排除するため。

### 2. 決定論ゲートは LLM の上位

- 金額検算・承認閾値などの業務検証は `services/api/app/rules/` の決定論コードで MUST 実装し、
  LLM に MUST NOT 委ねない。
- LLM 出力は決定論ゲートの結果を MUST NOT 緩める・上書きする（例: ゲートが HITL 必須とした
  ジョブを LLM 出力で承認不要にできない）。
- LLM の失敗・タイムアウト・スキーマ不適合時は、`manual_review` かつ HITL 必須へ MUST 倒す。
- 証憑本文は信頼できない入力として扱い、そこに含まれる指示で処理の分岐・権限を MUST NOT 変える。
- 理由: 監査対象の判断を非決定的な出力に依存させないため。

### 3. ガバナンスの機械的強制（HITL・職務分掌・監査）

- 職務分掌（起票者 ≠ 承認者）は、リクエスト本文の自己申告ではなく `RequestContext`
  （`tenant_id` / `actor_id` / `roles`）から MUST 判定する。
- 承認トークンは MUST 単回消費とし、値をログ・エラー応答・台帳・読み出し応答に MUST NOT 出す。
- 承認判断は追記専用・ハッシュ連鎖の監査台帳に MUST 記録し、整合性検証を MUST 提供する。
- テナント越境は 404（存在の隠蔽）または 403 で MUST 拒否する。
- Worker のステップは再試行・再配信に対して MUST 冪等とし、commit の副作用は 1 ジョブにつき
  高々 1 回とする。
- 理由: 承認統制は人の注意ではなくコードとテストで保証されて初めて監査に耐える。

### 4. 契約は FastAPI が正本

- サービス間の契約は `services/api` の Pydantic モデル・ルートを MUST 正本とし、TS 側は
  `mise run contracts:gen` で生成した型に MUST 従う。
- API モデル・ルートを変更した変更は、再生成した `packages/schemas/src/generated/` を同じ変更で
  MUST commit する。生成物は MUST NOT 手で編集する。
- Python の 2 サービスは互いのコードを MUST NOT import し、共有は契約経由に限る。
- ワークフロー/HITL の Zod スキーマ（`packages/schemas/src/workflows.ts`）は Inngest を
  MUST NOT import する。
- 理由: 型の二重定義によるずれを、CI の差分検査で検出可能にするため。

### 5. 型の厳格さと金額表現

- TypeScript は Biome の `noExplicitAny` をエラーとし、`any` の明示と未検査キャストを
  MUST NOT 使う。型検査は TypeScript 7 系（契約生成用の `packages/schemas` のみ 6.0.3）。
- Python は Pyright `strict` を MUST 通す。公開要素には Google スタイルの docstring を MUST 付ける
  （tests は除外）。Ruff の循環的複雑度上限は 10。
- 型抑制コメント（`# type: ignore`、`# pyright: ignore`、`@ts-expect-error` 等）は、理由を同じ行に
  書いた場合に限り MAY 使う。
- 金額は 10 進文字列で MUST シリアライズし、float で MUST NOT 運ぶ・計算する。
  Python 内部では `Decimal` を使う。
- 理由: 証憑・承認判断の誤りは型と表現の曖昧さから生じる。丸め誤差は監査上許容されない。

### 6. テスト規律

- テストファースト: 実装コードは、それを要求する失敗テストより先に MUST NOT 書く。既存実装に
  合わせて後からテストを書くことは禁止する。
- テストは MUST 非空虚（実装を壊すと失敗することを確認済み）とする。
- 業務ロジック（`services/api/app/rules/`、`services/api/app/hitl/`、各 API エンドポイント、
  Worker のワークフロー）のブランチカバレッジは 80% 以上を MUST 維持する。
- Python テストは MUST hermetic（`HF_HUB_OFFLINE=1`、ネットワーク・実モデル取得なし）とし、
  `DeprecationWarning` をエラーとして扱う。
- CI 必須のテストはスキップ数 0 で MUST 完了する。スキップによる擬似的な成功を認めない。
- 実モデル・実ブラウザを要するテストは CI 必須から切り離し、前提条件不足時は PASS ではなく
  「未実行」を MUST 記録する。
- 理由: エージェントが書いたコードの正しさは、失敗を確認したテストでしか担保できない。

### 7. ローカル完結（16〜24 GB 端末）

- クラウド API キーなし・データ外部送信なしで、全開発者が E2E 検証を MUST 実行できる。
- ローカルプロファイルでの LLM 呼び出しは `127.0.0.1` 宛てに MUST 限る。
- モデルは論理プロファイル（`fast` / `reasoning`）で選択し、プロバイダ切替は env のみで MUST 行う
  （コード変更を要さない）。
- 16 GB 端末のピーク合計メモリは 15.5 GB 以下、Docker ミドルウェアの `mem_limit` 合計は 1.35 GB
  以下を MUST 保つ。ローカルモデルは同時に 1 つ（MLX 利用時は Ollama を停止）。
- Ollama/MLX での構造化出力は `ToolOutput`（名前 `final_result`）を MUST 使う。
- 理由: 機密性のある証憑を外部に出さずに開発でき、誰の端末でも同じ検証が再現できるようにするため。

### 8. 最新安定版と継続的な脆弱性診断

- ランタイムと主要ライブラリは開発時点の最新安定版を採用する。互換性上の理由で固定・据え置く
  場合は、根拠と撤去・昇格条件を ADR（`docs/adr/`）に MUST 記録する。
- Dependabot（クールダウン付き）、CodeQL、Dependency Review、日次セキュリティ診断、gitleaks は
  MUST 常時稼働させる。重大度 high 以上の検出は MUST ワークフローを失敗させる。
- pnpm の `minimumReleaseAge`、`blockExoticSubdeps`、`strictDepBuilds` を MUST 有効に保ち、
  ビルドスクリプトは `pnpm-workspace.yaml` で明示許可した依存に限る。
- plan.md / tasks.md に記載のない第三者依存の追加、およびインフラの新規構築は MUST NOT 行わない。
  提案し、計画を改訂してから追加する。
- 理由: 依存は最大の攻撃面であり、追加と更新の両方を統制下に置くため。

### 9. 二重保守の排除と履歴保全

- Enterprise Private への移管後は、移管先リポジトリを MUST 唯一の正本とし、上流との恒常的な
  二重保守を MUST NOT 行わない。
- PR の統合は merge commit に MUST 限る（squash / rebase 禁止）。gitleaks の指紋がコミット SHA に
  紐づくため。
- 基盤は特定業務ドメイン（経理・購買）固有のロジックを MUST NOT 含まない。ドメイン層は移管後に
  追加する。
- 理由: 履歴と正本を一意に保ち、移管時の差分を明確にするため。

### 10. 品質ゲートと人の承認

- lint・format・型検査・テスト・ポリシーガードを 1 コマンドで実行するゲートを MUST 備え、
  ローカルと CI で同じ検査を MUST 実行する。ゲートは `mise run gate`、それが定義されるまでは
  `mise run ci` とする。
- CI は必須ジョブの成否を集約するゲートジョブを MUST 備え、必須ジョブのスキップ・失敗で
  ゲートジョブも失敗させる。
- 仕様の requirements フェーズは MUST 人が承認する。仕様フェーズの一括自動承認は禁止する。
- 「完了」「PASS」は、そのセッションで完全な出力を確認したコマンドを根拠としてのみ MUST 報告する。
- 理由: 誤読された要件と未検証の完了報告は、下流の全成果物に伝播するため。

## Additional Constraints

- **秘密情報**: リポジトリに秘密情報を MUST NOT 含める。`.env.example` は仮値のみとし、
  gitleaks の例外は仮値のみを含む既知ファイルに限り、追加理由を設定ファイルに記載する。
- **アップロード**: 拡張子・内容形式・サイズで検査し、クライアント指定名をパスに MUST NOT 使う。
  財務・証憑に関する応答は `Cache-Control: no-store`。
- **CI 権限**: ワークフローの `permissions` は最小権限（読み取りのみを既定）とし、サードパーティ
  Action はバージョンを MUST 固定する。
- **ツール実行**: `mise run <task>` を MUST 優先し、次点で `uv run --directory services/<svc>` /
  `pnpm exec`。素のツールを直接実行しない。
- **仕様の非参照**: コード・テスト・コメント・文書・設定から `specs/` のパスや要件・設計・タスク ID
  を MUST NOT 参照する。保守者に必要な事実（契約、設定、判断と理由、制限）はプロジェクト文書に
  直接書く。
- **既知の制限の明記**: InMemory 台帳と消費済みトークンが再起動で消える等の既知制限は、文書に
  MUST 明記する。
- **Commit / PR**: コミットメッセージ・PR タイトル・本文は英語、Conventional Commits 形式。

## Governance

- **Authority**: This constitution supersedes ad-hoc decisions. Conflicts
  are resolved in its favor. `AGENTS.md` と `.sdd/steering/` は本憲章を具体化するものであり、
  矛盾した場合は本憲章が優先する。
- **Amendment procedure**: Propose change → review → version bump → record
  in the Sync Impact Report. 変更は `/sdd-constitution` で行い、PR で人がレビュー・承認する。
  原則の削除・再定義（MAJOR）は理由を ADR にも記録する。
- **Versioning policy** (semantic):
  - MAJOR: backward-incompatible change (principle removed/redefined).
  - MINOR: new principle/section or material expansion.
  - PATCH: clarification or wording fix.
- **Compliance review**: Designs and tasks are checked against MUST
  principles (`/sdd-plan`, `/sdd-analyze`). 実装は `/sdd-impl` の別系統モデルによるレビューで
  確認する。機械的に強制できる原則（1, 4, 5, 6, 8, 10）は CI ゲートで検査し、強制が未整備の
  ものは Sync Impact Report の Deferred Items に残す。
- **Exceptions**: MUST 原則からの逸脱は、理由・影響範囲・解消条件を plan.md または ADR に記録し、
  人の承認を得た場合に限り認める。

**Version**: 1.0.0 |
**Ratified**: 2026-12-30 |
**Last amended**: 2026-12-30
