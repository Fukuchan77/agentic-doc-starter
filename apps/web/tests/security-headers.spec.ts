import { NextRequest } from "next/server";
import { describe, expect, it, vi } from "vitest";
import { buildPageCsp, config, proxy } from "@/proxy";
import nextConfig from "../next.config";
import webPackage from "../package.json";

describe("security headers and CSP proxy", () => {
  it("configures global security headers and /api CSP", async () => {
    const rules = (await nextConfig.headers?.()) ?? [];
    const globalRule = rules.find((r) => r.source === "/(.*)");
    expect(globalRule).toBeDefined();
    const headerKeys = new Set((globalRule?.headers ?? []).map((h) => h.key));
    expect(headerKeys.has("X-Content-Type-Options")).toBe(true);
    expect(headerKeys.has("X-Frame-Options")).toBe(true);
    expect(headerKeys.has("Referrer-Policy")).toBe(true);
    expect(headerKeys.has("Cache-Control")).toBe(true);

    const apiRule = rules.find((r) => r.source === "/api/:path*");
    expect(apiRule).toBeDefined();
    const apiCsp = apiRule?.headers.find((h) => h.key === "Content-Security-Policy")?.value;
    expect(apiCsp).toContain("default-src 'none'");
    expect(apiCsp).toContain("frame-ancestors 'none'");
  });

  it("generates unique nonce CSP per request and excludes /api from matcher", () => {
    const r1 = proxy(new NextRequest("http://127.0.0.1:3000/"));
    const r2 = proxy(new NextRequest("http://127.0.0.1:3000/"));
    const csp1 = r1.headers.get("Content-Security-Policy") ?? "";
    const csp2 = r2.headers.get("Content-Security-Policy") ?? "";
    expect(csp1).toContain("frame-ancestors 'none'");
    expect(csp1).toContain("'nonce-");
    expect(csp1).not.toBe(csp2);

    expect(buildPageCsp("abc")).toContain("'nonce-abc'");
    expect(config.matcher[0]).toContain("(?!api|");
  });
});

describe("local development settings", () => {
  it("lets the dev server serve its scripts to 127.0.0.1", () => {
    expect(nextConfig.allowedDevOrigins).toContain("127.0.0.1");
  });

  it("listens on loopback only, because the dev identity has no authentication", () => {
    for (const name of ["dev", "start"] as const) {
      expect(webPackage.scripts[name]).toContain("-H 127.0.0.1");
    }
  });

  it("allows eval for React debugging in development and nowhere else", () => {
    vi.stubEnv("NODE_ENV", "development");
    expect(buildPageCsp("abc")).toContain("'unsafe-eval'");
    vi.stubEnv("NODE_ENV", "production");
    expect(buildPageCsp("abc")).not.toContain("'unsafe-eval'");
    vi.unstubAllEnvs();
  });
});
