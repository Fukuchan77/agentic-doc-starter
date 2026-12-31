"use client";

import { useEffect, useState } from "react";

export const TERMINAL_STATUSES = new Set(["completed", "rejected", "expired", "failed"]);
export const POLL_INTERVAL_MS = 3000;

export interface JobStatusView {
  readonly jobId: string;
  readonly status: string;
  readonly failure?: {
    readonly code: string;
    readonly message: string;
  };
}

export function statusLabel(status: string): string {
  switch (status) {
    case "queued":
      return "待機中";
    case "parsing":
      return "解析中";
    case "analyzing":
      return "分析中";
    case "awaiting_approval":
      return "承認待ち";
    case "completed":
      return "完了";
    case "rejected":
      return "却下";
    case "expired":
      return "期限切れ";
    case "failed":
      return "失敗";
    default:
      return status;
  }
}

export interface PollerDeps {
  readonly fetchFn: typeof fetch;
  readonly setIntervalFn: typeof setInterval;
  readonly clearIntervalFn: typeof clearInterval;
  readonly intervalMs?: number;
}

export function startJobStatusPolling(
  jobId: string,
  onUpdate: (data: JobStatusView) => void,
  deps: PollerDeps,
  onError: (message: string) => void = () => undefined,
): () => void {
  // Browsers reject these functions with "Illegal invocation" when called as methods of `deps`.
  const { fetchFn, setIntervalFn, clearIntervalFn, intervalMs = POLL_INTERVAL_MS } = deps;
  let stopped = false;
  let started = 0;
  let newestApplied = 0;

  const stop = (): void => {
    if (!stopped) {
      stopped = true;
      clearIntervalFn(timer);
    }
  };

  const poll = async (): Promise<void> => {
    if (stopped) {
      return;
    }
    started += 1;
    const sequence = started;
    const response = await fetchFn(`/api/jobs/${encodeURIComponent(jobId)}`, {
      cache: "no-store",
    });
    if (!response.ok) {
      if (stopped) {
        return;
      }
      if (response.status === 404) {
        onError("ジョブが見つかりません。");
        stop();
      } else if (response.status === 401) {
        // Another tab can still choose a dev identity, so keep asking.
        onError("利用者が設定されていません。");
      }
      return;
    }
    const data = (await response.json()) as JobStatusView;
    // Requests can overlap, so a slow answer must not replace a newer or final one.
    if (stopped || sequence < newestApplied) {
      return;
    }
    newestApplied = sequence;
    onUpdate(data);
    if (TERMINAL_STATUSES.has(data.status)) {
      stop();
    }
  };

  const timer = setIntervalFn(() => {
    void poll();
  }, intervalMs);

  return stop;
}

export interface JobStatusPanelProps {
  readonly initial: JobStatusView;
}

export function JobStatusPanel({ initial }: JobStatusPanelProps) {
  const [view, setView] = useState<JobStatusView>(initial);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (TERMINAL_STATUSES.has(view.status)) {
      return;
    }
    return startJobStatusPolling(
      view.jobId,
      (next) => {
        setError(null);
        setView(next);
      },
      { fetchFn: fetch, setIntervalFn: setInterval, clearIntervalFn: clearInterval },
      setError,
    );
  }, [view.jobId, view.status]);

  return (
    <section aria-live="polite" style={{ border: "1px solid #d4d4d8", padding: "1rem" }}>
      <p>
        <strong>ジョブ ID:</strong> <code>{view.jobId}</code>
      </p>
      {error !== null ? (
        <p role="alert">エラー: {error}</p>
      ) : (
        <p>
          <strong>状態:</strong> {statusLabel(view.status)} ({view.status})
        </p>
      )}
      {view.status === "failed" && view.failure ? (
        <p>
          <strong>失敗コード:</strong> <code>{view.failure.code}</code> — {view.failure.message}
        </p>
      ) : null}
    </section>
  );
}
