import { resolveUiModelTarget } from "@/lib/ai/registry";

export const dynamic = "force-dynamic";

export default function HomePage() {
  const fastTarget = resolveUiModelTarget("fast");
  const reasoningTarget = resolveUiModelTarget("reasoning");

  return (
    <main style={{ maxWidth: "720px", margin: "0 auto" }}>
      <h1>agentic-doc-starter</h1>
      <p>
        Next.js 16.5 + Vercel AI SDK 7 + Inngest HITL Worker + FastAPI (Pydantic AI &amp; Docling).
      </p>
      <section
        style={{
          border: "1px solid #d4d4d8",
          borderRadius: "8px",
          padding: "1rem",
          marginTop: "1.5rem",
        }}
      >
        <h2>Active US/EU/JP Model Profiles</h2>
        <ul>
          <li>
            <strong>fast</strong>: <code>{fastTarget.spec}</code>
          </li>
          <li>
            <strong>reasoning</strong>: <code>{reasoningTarget.spec}</code>
          </li>
        </ul>
      </section>
    </main>
  );
}
