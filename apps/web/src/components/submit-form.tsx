"use client";

import { useRouter } from "next/navigation";
import { type FormEvent, useState } from "react";

export interface SubmitFormProps {
  readonly initialError?: string;
}

export function SubmitForm({ initialError }: SubmitFormProps) {
  const router = useRouter();
  const [subtotalAmount, setSubtotalAmount] = useState("");
  const [taxAmount, setTaxAmount] = useState("");
  const [totalAmount, setTotalAmount] = useState("");
  const [error, setError] = useState<string | null>(initialError ?? null);
  const [submitting, setSubmitting] = useState(false);

  async function handleSubmit(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    setError(null);
    setSubmitting(true);

    try {
      const formData = new FormData(event.currentTarget);
      const response = await fetch("/api/jobs", {
        method: "POST",
        headers: {
          "Idempotency-Key": crypto.randomUUID(),
        },
        body: formData,
      });

      const payload = (await response.json().catch(() => null)) as {
        jobId?: string;
        message?: string;
        code?: string;
      } | null;

      if (!response.ok || !payload?.jobId) {
        setError(payload?.message ?? payload?.code ?? `Request failed (${response.status})`);
        return;
      }

      router.push(`/jobs/${payload.jobId}`);
    } catch {
      setError("送信中にネットワークエラーが発生しました。");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <form onSubmit={handleSubmit} style={{ display: "grid", gap: "1rem", maxWidth: "520px" }}>
      <p>対応形式は PDF・PPTX・XLSX の 3 種のみです（最大 20 MiB）。</p>

      <div>
        <label htmlFor="document-file">証憑ファイル</label>
        <input
          id="document-file"
          name="file"
          type="file"
          accept=".pdf,.pptx,.xlsx"
          required
          style={{ display: "block", marginTop: "0.25rem" }}
        />
      </div>

      <div>
        <label htmlFor="subtotal-amount">小計（10 進文字列）</label>
        <input
          id="subtotal-amount"
          name="subtotalAmount"
          type="text"
          inputMode="decimal"
          value={subtotalAmount}
          onChange={(e) => setSubtotalAmount(e.target.value)}
          required
          style={{ display: "block", marginTop: "0.25rem", width: "100%" }}
        />
      </div>

      <div>
        <label htmlFor="tax-amount">消費税（10 進文字列）</label>
        <input
          id="tax-amount"
          name="taxAmount"
          type="text"
          inputMode="decimal"
          value={taxAmount}
          onChange={(e) => setTaxAmount(e.target.value)}
          required
          style={{ display: "block", marginTop: "0.25rem", width: "100%" }}
        />
      </div>

      <div>
        <label htmlFor="total-amount">合計（10 進文字列）</label>
        <input
          id="total-amount"
          name="totalAmount"
          type="text"
          inputMode="decimal"
          value={totalAmount}
          onChange={(e) => setTotalAmount(e.target.value)}
          required
          style={{ display: "block", marginTop: "0.25rem", width: "100%" }}
        />
      </div>

      {error !== null ? (
        <div role="alert" style={{ border: "1px solid #991b1b", padding: "0.75rem" }}>
          <strong>エラー:</strong> {error}
        </div>
      ) : null}

      <button type="submit" disabled={submitting} style={{ padding: "0.6rem 1rem" }}>
        {submitting ? "送信中..." : "ジョブを起票"}
      </button>
    </form>
  );
}
