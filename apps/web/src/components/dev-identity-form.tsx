"use client";

import { type FormEvent, useState } from "react";

export function DevIdentityForm() {
  const [tenantId, setTenantId] = useState("tenant-local");
  const [actorId, setActorId] = useState("user-requester");
  const [roles, setRoles] = useState("requester");
  const [message, setMessage] = useState<string | null>(null);

  async function handleSubmit(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    setMessage(null);
    const roleList = roles
      .split(",")
      .map((r) => r.trim())
      .filter((r) => r.length > 0);
    const response = await fetch("/api/dev/identity", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ tenantId, actorId, roles: roleList }),
    });
    if (response.ok) {
      setMessage("開発用利用者を切り替えました。");
    } else {
      setMessage(`切り替えに失敗しました (${response.status})`);
    }
  }

  return (
    <form onSubmit={handleSubmit} style={{ display: "grid", gap: "1rem", maxWidth: "480px" }}>
      <div>
        <label htmlFor="dev-tenant">テナント ID</label>
        <input
          id="dev-tenant"
          type="text"
          value={tenantId}
          onChange={(e) => setTenantId(e.target.value)}
          required
          style={{ display: "block", width: "100%" }}
        />
      </div>
      <div>
        <label htmlFor="dev-actor">利用者 ID</label>
        <input
          id="dev-actor"
          type="text"
          value={actorId}
          onChange={(e) => setActorId(e.target.value)}
          required
          style={{ display: "block", width: "100%" }}
        />
      </div>
      <div>
        <label htmlFor="dev-roles">ロール（カンマ区切り: requester, approver）</label>
        <input
          id="dev-roles"
          type="text"
          value={roles}
          onChange={(e) => setRoles(e.target.value)}
          required
          style={{ display: "block", width: "100%" }}
        />
      </div>
      {message ? <p role="status">{message}</p> : null}
      <button type="submit">利用者を切り替え</button>
    </form>
  );
}
