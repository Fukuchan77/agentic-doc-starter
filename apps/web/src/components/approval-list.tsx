"use client";

import { useEffect, useState } from "react";

export interface ApprovalItem {
  readonly jobId: string;
  readonly requesterId: string;
  readonly approvalToken: string;
  readonly awaitingSince: string;
  readonly isOwnJob: boolean;
  readonly proposal: {
    readonly category: string;
    readonly subtotal_amount: string;
    readonly tax_amount: string;
    readonly total_amount: string;
    readonly summary: string;
    readonly confidence: number;
    readonly evidence_refs: readonly {
      readonly page_number: number;
      readonly snippet: string;
    }[];
    readonly deterministic_checks: readonly {
      readonly rule_code: string;
      readonly status: string;
      readonly message: string;
    }[];
  };
}

export type LoadApprovalsResult =
  | { readonly ok: true; readonly items: readonly ApprovalItem[] }
  | { readonly ok: false; readonly message: string };

/** Fetch the caller's pending approvals; failures become a message shown on screen. */
export async function loadApprovals(fetchFn: typeof fetch): Promise<LoadApprovalsResult> {
  try {
    const response = await fetchFn("/api/approvals", { cache: "no-store" });
    if (response.ok) {
      return { ok: true, items: (await response.json()) as ApprovalItem[] };
    }
    const payload = (await response.json().catch(() => null)) as { message?: string } | null;
    return { ok: false, message: payload?.message ?? `Request failed (${response.status})` };
  } catch {
    return { ok: false, message: "通信中にネットワークエラーが発生しました。" };
  }
}

export interface ApprovalListProps {
  /** Rows to show without loading. Omit to load them from the BFF. */
  readonly initialItems?: readonly ApprovalItem[];
  readonly submittingJobId?: string | null;
  readonly deliveredResults?: Readonly<Record<string, boolean>>;
}

export function ApprovalList({
  initialItems,
  submittingJobId: controlledSubmittingId = null,
  deliveredResults: controlledDelivered = {},
}: ApprovalListProps) {
  const [items, setItems] = useState<readonly ApprovalItem[] | null>(initialItems ?? null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [submittingJobId, setSubmittingJobId] = useState<string | null>(controlledSubmittingId);
  const [comments, setComments] = useState<Record<string, string>>({});
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [deliveredResults, setDeliveredResults] =
    useState<Record<string, boolean>>(controlledDelivered);

  useEffect(() => {
    if (initialItems !== undefined) {
      return;
    }
    let active = true;
    void loadApprovals(fetch).then((result) => {
      if (!active) {
        return;
      }
      if (result.ok) {
        setItems(result.items);
      } else {
        setLoadError(result.message);
      }
    });
    return () => {
      active = false;
    };
  }, [initialItems]);

  async function decide(item: ApprovalItem, decision: "approved" | "rejected"): Promise<void> {
    setSubmittingJobId(item.jobId);
    setErrors((prev) => {
      const next = { ...prev };
      delete next[item.jobId];
      return next;
    });

    try {
      const comment = comments[item.jobId];
      const response = await fetch(`/api/approvals/${encodeURIComponent(item.jobId)}/decision`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          decision,
          approvalToken: item.approvalToken,
          ...(comment ? { comment } : {}),
        }),
      });
      const payload = (await response.json().catch(() => null)) as {
        eventDelivered?: boolean;
        message?: string;
        code?: string;
      } | null;

      if (!response.ok) {
        setErrors((prev) => ({
          ...prev,
          [item.jobId]: payload?.message ?? payload?.code ?? `Request failed (${response.status})`,
        }));
        return;
      }

      const delivered = payload?.eventDelivered ?? true;
      setDeliveredResults((prev) => ({ ...prev, [item.jobId]: delivered }));
      if (delivered) {
        setItems((prev) => (prev ?? []).filter((row) => row.jobId !== item.jobId));
      }
    } catch {
      setErrors((prev) => ({
        ...prev,
        [item.jobId]: "通信中にネットワークエラーが発生しました。",
      }));
    } finally {
      setSubmittingJobId(null);
    }
  }

  if (loadError !== null) {
    return <p role="alert">エラー: {loadError}</p>;
  }
  if (items === null) {
    return <p role="status">読み込み中...</p>;
  }
  if (items.length === 0) {
    return <p>承認待ちのジョブはありません。</p>;
  }

  return (
    <div style={{ display: "grid", gap: "1rem" }}>
      {items.map((item) => {
        const isDisabled = item.isOwnJob || submittingJobId === item.jobId;
        const delivered = deliveredResults[item.jobId];
        const error = errors[item.jobId];
        return (
          <article
            key={item.jobId}
            style={{ border: "1px solid #d4d4d8", borderRadius: "6px", padding: "1rem" }}
          >
            <input type="hidden" name="approvalToken" value={item.approvalToken} readOnly />
            <h2>ジョブ: {item.jobId}</h2>
            <p>
              <strong>起票者:</strong> {item.requesterId} / <strong>信頼度:</strong>{" "}
              {item.proposal.confidence}
            </p>
            <p>
              <strong>申告金額:</strong> 小計 {item.proposal.subtotal_amount} / 税{" "}
              {item.proposal.tax_amount} / 合計 {item.proposal.total_amount}
            </p>
            <p>
              <strong>分類提案:</strong> {item.proposal.category} — {item.proposal.summary}
            </p>

            <div>
              <strong>証憑:</strong>
              <ul>
                {item.proposal.evidence_refs.map((ev) => (
                  <li key={`${item.jobId}-ev-${ev.page_number}-${ev.snippet.slice(0, 24)}`}>
                    p.{ev.page_number}: {ev.snippet}
                  </li>
                ))}
              </ul>
            </div>

            <div>
              <strong>決定論チェック:</strong>
              <ul>
                {item.proposal.deterministic_checks.map((chk) => (
                  <li key={`${item.jobId}-${chk.rule_code}`}>
                    [{chk.status}] {chk.rule_code}: {chk.message}
                  </li>
                ))}
              </ul>
            </div>

            {item.isOwnJob ? <p>起票者本人は承認できません</p> : null}

            {delivered === false ? <p>判断は記録済み。反映は最大 1 時間後</p> : null}

            {error ? <p role="alert">エラー: {error}</p> : null}

            <div style={{ marginBottom: "0.75rem" }}>
              <label htmlFor={`comment-${item.jobId}`}>コメント（任意・1000 文字まで）</label>
              <input
                id={`comment-${item.jobId}`}
                type="text"
                maxLength={1000}
                value={comments[item.jobId] ?? ""}
                onChange={(e) => setComments((prev) => ({ ...prev, [item.jobId]: e.target.value }))}
                style={{ display: "block", width: "100%", marginTop: "0.25rem" }}
              />
            </div>

            <div style={{ display: "flex", gap: "0.75rem" }}>
              <button
                type="button"
                disabled={isDisabled}
                onClick={() => void decide(item, "approved")}
              >
                承認
              </button>
              <button
                type="button"
                disabled={isDisabled}
                onClick={() => void decide(item, "rejected")}
              >
                却下
              </button>
            </div>
          </article>
        );
      })}
    </div>
  );
}
