import type { FailureCode } from "@starter/schemas/workflows";

export interface StepFailure {
  readonly code: FailureCode;
  readonly message: string;
}

export type StepOutcome<T> =
  { readonly ok: true; readonly value: T } | { readonly ok: false; readonly failure: StepFailure };

export function stepOk<T>(value: T): StepOutcome<T> {
  return { ok: true, value };
}

export function stepFail<T = never>(code: FailureCode, message: string): StepOutcome<T> {
  return { ok: false, failure: { code, message } };
}
