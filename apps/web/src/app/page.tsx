import { SubmitForm } from "@/components/submit-form";

export const dynamic = "force-dynamic";

export default function HomePage() {
  return (
    <main style={{ maxWidth: "720px", margin: "0 auto" }}>
      <h1>証憑ジョブ起票</h1>
      <SubmitForm />
    </main>
  );
}
