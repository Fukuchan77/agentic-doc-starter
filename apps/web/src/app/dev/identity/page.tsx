import { notFound } from "next/navigation";
import { DevIdentityForm } from "@/components/dev-identity-form";
import { isLocalAppEnv } from "@/lib/access/identity";

export const dynamic = "force-dynamic";

export default function DevIdentityPage() {
  if (!isLocalAppEnv()) {
    notFound();
  }

  return (
    <main style={{ maxWidth: "640px", margin: "0 auto" }}>
      <h1>開発用利用者切替（local 専用）</h1>
      <DevIdentityForm />
    </main>
  );
}
