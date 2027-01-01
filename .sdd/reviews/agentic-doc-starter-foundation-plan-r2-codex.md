HEAD: 854de6f19fb713ba7ba45402f00474be0b35031eca02c767b2e91ca046f46caf

## Critique
### [LOW] CSV の内容形式検査を求める調査判断が残っている
**Location**: specs/agentic-doc-starter-foundation/research.md:98  
**Issue**: CSV を許可形式から除外して 415 にする決定と矛盾して、調査記録が CSV の内容形式検査を実装するよう指示している。  
**Evidence**: 「`HTML と CSV は「UTF-8 として復号でき、NUL バイトを含まない」ことを確認する`」  
**Confidence**: high  
**Proof**: 許可拡張子集合を `{.pdf, .pptx, .xlsx, .html}` とする計画整合性テストでは、CSV の検査を要求するこの記述だけが集合外の形式を扱うため失敗する。  
**Fix**: research.md の当該判断を HTML のみへ修正し、CSV は拡張子検査で直ちに 415 となるため内容形式検査を行わない、と明記する。  

### [LOW] Inngest Dev Server イメージの依存審査が未完了のまま残っている
**Location**: specs/agentic-doc-starter-foundation/research.md:135  
**Issue**: 導入する Docker イメージのライセンスが「未確認」で、実装時確認へ先送りされているため、依存追加前の供給網審査記録として完結していない。  
**Evidence**: 「`inngest/inngest` イメージ（docker compose） ... `未確認（実装時に確認）``」  
**Confidence**: high  
**Proof**: 依存一覧の License 列に未確認値を許容しない検査を追加すると、この行が失敗する。  
**Fix**: 実装前に公式イメージのライセンス、固定する digest、イメージの提供元、および起動時に追加取得される実行物の有無を確認して表へ記録する。問題があれば代替手段を決定する。  

## Resolved
1. resolved — DOCX/CSV は spec 1.1・3.2、Web BFF、Document Service、既知制限で一貫して許可形式から除外され、415 に統一された。  
2. partially — 合計が `HITL_AUTO_APPROVE_MAX_TOTAL` 以上の経路は LLM が `requires_hitl` を下げられず、残る上限未満・全件 pass の経路は人の承認済み憲章例外として明示・テスト固定された。  
3. resolved — `measure-nfr` が対象 API、ウォームアップ、試行回数、p95 閾値、全プロセス RSS、15.5 GB 判定、結果保存、`NOT_RUN` を定義した。  
4. partially — イベント送信失敗でも台帳ポーリングにより最大 1 時間で回収できるが、BFF が送信失敗時に 200 を返し再送しない 1.7 の逸脱自体は明示的に残っている。  
5. resolved — 周回ごとの一意な `wait-decision-{n}`／`check-ledger-{n}`、固定された `awaiting_since + 7 日` の期限、最大約 168 周回・約 340 ステップ、およびポーリング競合テストにより、イベント取りこぼしは次回確認まで最大 1 時間で回収する設計になった。  
6. resolved — Document Service の 200・413・415・422・503 を含む全応答へ `Cache-Control: no-store` を付与し、ミドルウェアと API テストの責務が定義された。  
7. partially — npm/Python 依存について license、install script、直接依存数、提供元が追記されたが、Inngest Dev Server イメージのライセンス確認は未完了である。  
8. resolved — Summary が承認トークンを承認待ち一覧のために平文でメモリ内だけに保持すると明記し、後段の契約と整合した。  

## Verdict
APPROVE_WITH_NOTES
## Adjudication

Adjudicated by the calling session (Claude) on 2026-12-30.

| Finding | Decision | Evidence |
|---------|----------|----------|
| CSV content check left in research.md:98 | stands (LOW), fixed | research.md:98 now limits the content check to PDF, OOXML and HTML. |
| Inngest Dev Server image license unverified | stands (LOW), fixed | License read from github.com/inngest/inngest LICENSE: SSPL-1.0, Apache-2.0 after 3 years; unmodified local use is permitted, section 13 applies to offering it as a service. Recorded in research.md and plan.md (reviewed-decisions). The image digest pin remains an implementation-time step. |
| Resolved #2 "partially" | accepted | The residual risk below the cap is the approved constitution exception, not a plan defect. |
| Resolved #4 "partially" | accepted | The 1.7 deviation is recorded in the deviation list with its resolution condition (outbox in the next spec). |

Caller verdict: APPROVE_WITH_NOTES.
