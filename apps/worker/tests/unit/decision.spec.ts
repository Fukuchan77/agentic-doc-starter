import { describe, expect, it } from "vitest";
import {
  awaitDecisionPlan,
  MAX_POLL_ITERATIONS,
  MAX_WAIT_SECONDS,
  resolveDecision,
} from "../../src/steps/decision.ts";

describe("awaitDecisionPlan", () => {
  const awaitingSince = "2026-01-01T00:00:00.000Z";

  it("caps wait to 3600 seconds when more than 1 hour remains", () => {
    const plan = awaitDecisionPlan(awaitingSince, "2026-01-01T00:00:00.000Z", 0);
    expect(plan.done).toBe(false);
    expect(plan.timeoutSeconds).toBe(MAX_WAIT_SECONDS);
    expect(plan.deadlineIso).toBe("2026-01-08T00:00:00.000Z");
  });

  it("clamps wait to remaining time near deadline", () => {
    const plan = awaitDecisionPlan(awaitingSince, "2026-01-07T23:30:00.000Z", 167);
    expect(plan.done).toBe(false);
    expect(plan.timeoutSeconds).toBe(1800);
  });

  it("ends when now reaches fixed 7-day deadline", () => {
    const plan = awaitDecisionPlan(awaitingSince, "2026-01-08T00:00:00.000Z", 10);
    expect(plan.done).toBe(true);
    expect(plan.timeoutSeconds).toBe(0);
  });

  it("ends when completed iterations reach 168", () => {
    const plan = awaitDecisionPlan(awaitingSince, "2026-01-02T00:00:00.000Z", MAX_POLL_ITERATIONS);
    expect(plan.done).toBe(true);
    expect(plan.timeoutSeconds).toBe(0);
  });

  it("accepts Date objects", () => {
    const plan = awaitDecisionPlan(new Date(awaitingSince), new Date("2026-01-07T23:59:00.000Z"));
    expect(plan.done).toBe(false);
    expect(plan.timeoutSeconds).toBe(60);
  });
});

describe("resolveDecision", () => {
  it("returns commit when ledger has approved entry", () => {
    expect(
      resolveDecision({
        receivedEvent: false,
        ledgerEntries: [{ decision: "approved" }],
        isExpired: false,
      }),
    ).toEqual({ action: "commit" });
  });

  it("returns single commit when ledger has multiple approved entries", () => {
    expect(
      resolveDecision({
        receivedEvent: true,
        ledgerEntries: [{ decision: "approved" }, { decision: "approved" }],
        isExpired: false,
      }),
    ).toEqual({ action: "commit" });
  });

  it("returns rejected when ledger has rejected entry even after event/deadline", () => {
    expect(
      resolveDecision({
        receivedEvent: true,
        ledgerEntries: [{ decision: "rejected" }],
        isExpired: true,
      }),
    ).toEqual({ action: "rejected" });
  });

  it("fails with LEDGER_ENTRY_MISSING when event arrived without ledger entry", () => {
    const res = resolveDecision({
      receivedEvent: true,
      ledgerEntries: [],
      isExpired: false,
    });
    expect(res.action).toBe("failed");
    if (res.action === "failed") {
      expect(res.failure.code).toBe("LEDGER_ENTRY_MISSING");
    }
  });

  it("returns continue when no event, no ledger entry, and before deadline", () => {
    expect(
      resolveDecision({
        receivedEvent: false,
        ledgerEntries: [],
        isExpired: false,
      }),
    ).toEqual({ action: "continue" });
  });

  it("returns expired when deadline reached with no ledger entry", () => {
    expect(
      resolveDecision({
        receivedEvent: false,
        ledgerEntries: [],
        isExpired: true,
      }),
    ).toEqual({ action: "expired" });
  });

  it("prefers ledger over expiration on deadline boundary", () => {
    expect(
      resolveDecision({
        receivedEvent: false,
        ledgerEntries: [{ decision: "approved" }],
        isExpired: true,
      }),
    ).toEqual({ action: "commit" });
  });

  it("fails with LEDGER_ENTRY_MISSING when expiredConflict is true and ledger is empty", () => {
    const res = resolveDecision({
      receivedEvent: false,
      ledgerEntries: [],
      isExpired: true,
      expiredConflict: true,
    });
    expect(res.action).toBe("failed");
    if (res.action === "failed") {
      expect(res.failure.code).toBe("LEDGER_ENTRY_MISSING");
    }
  });
});
