import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import ApprovalsPage from "@/app/approvals/page";
import DevIdentityPage from "@/app/dev/identity/page";
import RootLayout from "@/app/layout";
import { type ApprovalItem, ApprovalList, loadApprovals } from "@/components/approval-list";
import { JobStatusPanel, POLL_INTERVAL_MS, startJobStatusPolling } from "@/components/job-status";
import { SubmitForm } from "@/components/submit-form";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn() }),
  notFound: () => {
    throw new Error("NEXT_NOT_FOUND");
  },
}));

vi.mock("next/headers", () => ({ headers: async () => new Headers() }));

afterEach(() => {
  vi.unstubAllEnvs();
});

/** Text a user can read on screen: markup without tags and attributes. */
function visibleText(html: string): string {
  return html.replace(/<[^>]*>/g, " ");
}

const SAMPLE_APPROVAL: ApprovalItem = {
  jobId: "00000000-0000-4000-8000-000000000303",
  requesterId: "req-1",
  approvalToken: "HIDDEN-APPROVAL-TOKEN",
  awaitingSince: "2026-01-01T00:00:00Z",
  isOwnJob: false,
  proposal: {
    category: "operating_expense",
    subtotal_amount: "100000",
    tax_amount: "10000",
    total_amount: "110000",
    summary: "Office supplies",
    confidence: 0.92,
    evidence_refs: [{ page_number: 2, snippet: "Total 110,000 JPY" }],
    deterministic_checks: [
      { rule_code: "AMOUNT_TOTAL_MATCH", status: "pass", message: "Subtotal + tax matches" },
    ],
  },
};

describe("SubmitForm", () => {
  it("renders labelled file input restricted to pdf/pptx/xlsx and displays text error", () => {
    const html = renderToStaticMarkup(<SubmitForm initialError="未対応の形式です" />);
    expect(html).toContain('for="document-file"');
    expect(html).toContain('accept=".pdf,.pptx,.xlsx"');
    for (const id of ["subtotal-amount", "tax-amount", "total-amount"]) {
      expect(html).toContain(`<label for="${id}">`);
      expect(html).toContain(`id="${id}"`);
    }
    expect(html).toContain("PDF・PPTX・XLSX");
    expect(html).toContain("未対応の形式です");
    expect(html).toContain('type="submit"');
  });
});

describe("JobStatusPanel and polling", () => {
  it("renders aria-live status text and failure code", () => {
    const html = renderToStaticMarkup(
      <JobStatusPanel
        initial={{
          jobId: "job-1",
          status: "failed",
          failure: { code: "EVIDENCE_UNAVAILABLE", message: "no bbox" },
        }}
      />,
    );
    expect(html).toContain('aria-live="polite"');
    expect(html).toContain("失敗");
    expect(html).toContain("EVIDENCE_UNAVAILABLE");
  });

  it("uses a 3 second polling interval", () => {
    expect(POLL_INTERVAL_MS).toBe(3000);
  });

  it("calls the timer and fetch functions unbound, as browsers require", async () => {
    vi.useFakeTimers();
    const receivers: unknown[] = [];
    const stop = startJobStatusPolling("job-1", () => undefined, {
      fetchFn: function (this: unknown) {
        receivers.push(this);
        return Promise.resolve(Response.json({ jobId: "job-1", status: "completed" }));
      } as typeof fetch,
      setIntervalFn: function (this: unknown, handler: () => void, ms?: number) {
        receivers.push(this);
        return setInterval(handler, ms);
      } as typeof setInterval,
      clearIntervalFn: function (this: unknown, timer?: NodeJS.Timeout) {
        receivers.push(this);
        clearInterval(timer);
      } as typeof clearInterval,
    });
    await vi.advanceTimersByTimeAsync(POLL_INTERVAL_MS);
    stop();
    expect(receivers).toEqual([undefined, undefined, undefined]);
    vi.useRealTimers();
  });

  it("ignores answers that arrive after a newer one or after polling stopped", async () => {
    vi.useFakeTimers();
    const answers: ((status: string) => void)[] = [];
    const fetchFn = (() =>
      new Promise<Response>((resolve) => {
        answers.push((status) => resolve(Response.json({ jobId: "job-1", status })));
      })) as typeof fetch;
    const updates: string[] = [];
    startJobStatusPolling("job-1", (view) => updates.push(view.status), {
      fetchFn,
      setIntervalFn: setInterval,
      clearIntervalFn: clearInterval,
    });
    await vi.advanceTimersByTimeAsync(POLL_INTERVAL_MS * 4);
    expect(answers).toHaveLength(4);

    answers[1]?.("analyzing");
    await vi.advanceTimersByTimeAsync(0);
    answers[0]?.("queued");
    await vi.advanceTimersByTimeAsync(0);
    expect(updates).toEqual(["analyzing"]);

    answers[2]?.("completed");
    await vi.advanceTimersByTimeAsync(0);
    answers[3]?.("awaiting_approval");
    await vi.advanceTimersByTimeAsync(0);
    expect(updates).toEqual(["analyzing", "completed"]);
    vi.useRealTimers();
  });

  it("polls every 3 seconds and stops on terminal status", async () => {
    vi.useFakeTimers();
    const fetchFn = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ jobId: "job-1", status: "analyzing" }), { status: 200 }),
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ jobId: "job-1", status: "completed" }), { status: 200 }),
      );
    const updates: string[] = [];

    startJobStatusPolling("job-1", (view) => updates.push(view.status), {
      fetchFn,
      setIntervalFn: setInterval,
      clearIntervalFn: clearInterval,
    });

    await vi.advanceTimersByTimeAsync(POLL_INTERVAL_MS);
    await vi.advanceTimersByTimeAsync(POLL_INTERVAL_MS);
    await vi.advanceTimersByTimeAsync(POLL_INTERVAL_MS * 3);

    expect(fetchFn).toHaveBeenCalledTimes(2);
    expect(updates).toEqual(["analyzing", "completed"]);
    vi.useRealTimers();
  });
});

describe("ApprovalList", () => {
  it("shows evidence/amounts, hides approval token in input, and disables own/submitting rows", () => {
    const html = renderToStaticMarkup(
      <ApprovalList
        initialItems={[{ ...SAMPLE_APPROVAL, isOwnJob: true }]}
        deliveredResults={{ [SAMPLE_APPROVAL.jobId]: false }}
      />,
    );
    expect(html).toContain("100000");
    expect(html).toContain("p.2: Total 110,000 JPY");
    expect(html).toContain("AMOUNT_TOTAL_MATCH");
    expect(html).toContain("起票者本人は承認できません");
    expect(html).toContain("判断は記録済み。反映は最大 1 時間後");
    expect(html).toContain('type="hidden"');
    expect(html).toContain("HIDDEN-APPROVAL-TOKEN");
    expect(visibleText(html)).not.toContain("HIDDEN-APPROVAL-TOKEN");
    expect(html).toContain('disabled=""');
  });

  it("disables submitting row", () => {
    const html = renderToStaticMarkup(
      <ApprovalList initialItems={[SAMPLE_APPROVAL]} submittingJobId={SAMPLE_APPROVAL.jobId} />,
    );
    expect(html).toContain('disabled=""');
  });

  it("loads pending approvals from the BFF and reports failures as text", async () => {
    const okFetch = vi
      .fn<typeof fetch>()
      .mockResolvedValue(new Response(JSON.stringify([SAMPLE_APPROVAL]), { status: 200 }));
    expect(await loadApprovals(okFetch)).toEqual({ ok: true, items: [SAMPLE_APPROVAL] });
    expect(okFetch).toHaveBeenCalledWith("/api/approvals", { cache: "no-store" });

    const forbidden = vi.fn<typeof fetch>().mockResolvedValue(
      new Response(JSON.stringify({ code: "FORBIDDEN_ROLE", message: "Role is required" }), {
        status: 403,
      }),
    );
    expect(await loadApprovals(forbidden)).toEqual({ ok: false, message: "Role is required" });

    const offline = vi.fn<typeof fetch>().mockRejectedValue(new TypeError("offline"));
    expect((await loadApprovals(offline)).ok).toBe(false);
  });

  it("does not claim the list is empty before the page has loaded it", () => {
    const html = renderToStaticMarkup(<ApprovalsPage />);
    expect(html).toContain("読み込み中");
    expect(html).not.toContain("承認待ちのジョブはありません");
    expect(renderToStaticMarkup(<ApprovalList initialItems={[]} />)).toContain(
      "承認待ちのジョブはありません",
    );
  });
});

describe("local-only dev identity UI", () => {
  it("renders the dev identity page only when APP_ENV=local", () => {
    vi.stubEnv("APP_ENV", "local");
    expect(renderToStaticMarkup(<DevIdentityPage />)).toContain("開発用利用者切替");
    vi.stubEnv("APP_ENV", "staging");
    expect(() => renderToStaticMarkup(<DevIdentityPage />)).toThrow("NEXT_NOT_FOUND");
  });

  it("links to submit and approvals always, and to dev identity only when local", async () => {
    vi.stubEnv("APP_ENV", "local");
    const local = renderToStaticMarkup(await RootLayout({ children: null }));
    expect(local).toContain('href="/"');
    expect(local).toContain('href="/approvals"');
    expect(local).toContain('href="/dev/identity"');
    vi.stubEnv("APP_ENV", "production");
    const production = renderToStaticMarkup(await RootLayout({ children: null }));
    expect(production).toContain('href="/approvals"');
    expect(production).not.toContain("/dev/identity");
  });
});

describe("job status polling errors", () => {
  async function pollOnce(status: number) {
    vi.useFakeTimers();
    const fetchFn = vi.fn(async () => Response.json({ code: "X" }, { status }));
    const errors: string[] = [];
    const stop = startJobStatusPolling(
      "job-1",
      () => undefined,
      { fetchFn, setIntervalFn: setInterval, clearIntervalFn: clearInterval },
      (message) => errors.push(message),
    );
    await vi.advanceTimersByTimeAsync(POLL_INTERVAL_MS * 2);
    stop();
    vi.useRealTimers();
    return { calls: fetchFn.mock.calls.length, errors };
  }

  it("says that an unknown job does not exist and stops asking", async () => {
    expect(await pollOnce(404)).toEqual({ calls: 1, errors: ["ジョブが見つかりません。"] });
  });

  it("asks for a dev identity and keeps polling", async () => {
    const result = await pollOnce(401);
    expect(result.calls).toBe(2);
    expect(result.errors[0]).toBe("利用者が設定されていません。");
  });

  it("stays quiet while the Agent API is temporarily unavailable", async () => {
    expect(await pollOnce(502)).toEqual({ calls: 2, errors: [] });
  });
});
