import { ApprovalList } from "@/components/approval-list";

export const dynamic = "force-dynamic";

export default function ApprovalsPage() {
  return (
    <main style={{ maxWidth: "840px", margin: "0 auto" }}>
      <h1>承認待ち一覧</h1>
      <ApprovalList />
    </main>
  );
}
