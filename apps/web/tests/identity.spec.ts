import { afterEach, describe, expect, it } from "vitest";
import { POST as devIdentityPost } from "@/app/api/dev/identity/route";
import { currentCaller, DEV_IDENTITY_COOKIE } from "@/lib/access/identity";

const ORIGINAL_APP_ENV = process.env.APP_ENV;

afterEach(() => {
  if (ORIGINAL_APP_ENV === undefined) {
    delete process.env.APP_ENV;
  } else {
    process.env.APP_ENV = ORIGINAL_APP_ENV;
  }
});

describe("currentCaller", () => {
  it("throws when APP_ENV is not local", () => {
    const req = new Request("http://127.0.0.1:3000/api/jobs");
    expect(() => currentCaller(req, { APP_ENV: "staging" })).toThrow();
    expect(() => currentCaller(req, { APP_ENV: undefined })).toThrow();
  });

  it("returns null when cookie is missing, malformed, or has invalid role", () => {
    expect(currentCaller(new Request("http://127.0.0.1:3000/"), { APP_ENV: "local" })).toBeNull();

    const broken = new Request("http://127.0.0.1:3000/", {
      headers: { cookie: `${DEV_IDENTITY_COOKIE}=not-json` },
    });
    expect(currentCaller(broken, { APP_ENV: "local" })).toBeNull();

    const badEscape = new Request("http://127.0.0.1:3000/", {
      headers: { cookie: `${DEV_IDENTITY_COOKIE}=%E0%A4%A` },
    });
    expect(currentCaller(badEscape, { APP_ENV: "local" })).toBeNull();

    const invalidRole = new Request("http://127.0.0.1:3000/", {
      headers: {
        cookie: `${DEV_IDENTITY_COOKIE}=${encodeURIComponent(JSON.stringify({ tenantId: "t1", actorId: "u1", roles: ["admin"] }))}`,
      },
    });
    expect(currentCaller(invalidRole, { APP_ENV: "local" })).toBeNull();

    const otherCookie = new Request("http://127.0.0.1:3000/", {
      headers: { cookie: "foo=bar; noequals" },
    });
    expect(currentCaller(otherCookie, { APP_ENV: "local" })).toBeNull();
  });

  it("parses a valid dev-identity cookie", () => {
    const identity = { tenantId: "tenant-1", actorId: "user-1", roles: ["requester"] };
    const req = new Request("http://127.0.0.1:3000/", {
      headers: {
        cookie: `other=1; ${DEV_IDENTITY_COOKIE}=${encodeURIComponent(JSON.stringify(identity))}`,
      },
    });
    expect(currentCaller(req, { APP_ENV: "local" })).toEqual(identity);
  });
});

describe("POST /api/dev/identity", () => {
  it("sets cookie and returns 204 when APP_ENV=local", async () => {
    process.env.APP_ENV = "local";
    const req = new Request("http://127.0.0.1:3000/api/dev/identity", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ tenantId: "t1", actorId: "u1", roles: ["approver"] }),
    });
    const res = await devIdentityPost(req);
    expect(res.status).toBe(204);
    expect(res.headers.get("cache-control")).toBe("no-store");
    expect(res.headers.get("set-cookie")).toContain(DEV_IDENTITY_COOKIE);
  });

  it("returns 400 for invalid payload when local", async () => {
    process.env.APP_ENV = "local";
    const req = new Request("http://127.0.0.1:3000/api/dev/identity", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ tenantId: "t1", actorId: "u1", roles: ["admin"] }),
    });
    const res = await devIdentityPost(req);
    expect(res.status).toBe(400);
    expect(res.headers.get("cache-control")).toBe("no-store");
  });

  it("returns 404 without setting cookie when APP_ENV=staging", async () => {
    process.env.APP_ENV = "staging";
    const req = new Request("http://127.0.0.1:3000/api/dev/identity", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ tenantId: "t1", actorId: "u1", roles: ["approver"] }),
    });
    const res = await devIdentityPost(req);
    expect(res.status).toBe(404);
    expect(res.headers.get("set-cookie")).toBeNull();
  });
});
