import type { Metadata } from "next";
import { headers } from "next/headers";
import Link from "next/link";
import type { ReactNode } from "react";
import { isLocalAppEnv } from "@/lib/access/identity";
import { CSP_NONCE_HEADER } from "@/proxy";

export const metadata: Metadata = {
  title: "agentic-doc-starter",
  description: "Production-ready polyglot Agentic AI workspace starter",
};

export default async function RootLayout({ children }: { readonly children: ReactNode }) {
  const headerStore = await headers();
  const nonce = headerStore.get(CSP_NONCE_HEADER) ?? undefined;
  const showDevLink = isLocalAppEnv();

  return (
    <html lang="ja" data-nonce={nonce}>
      <body style={{ fontFamily: "system-ui, sans-serif", margin: 0, padding: "2rem" }}>
        <nav
          aria-label="主要ナビゲーション"
          style={{
            display: "flex",
            gap: "1rem",
            borderBottom: "1px solid #d4d4d8",
            paddingBottom: "0.75rem",
            marginBottom: "1.5rem",
          }}
        >
          <Link href="/">起票</Link>
          <Link href="/approvals">承認待ち</Link>
          {showDevLink ? <Link href="/dev/identity">開発用利用者</Link> : null}
        </nav>
        {children}
      </body>
    </html>
  );
}
