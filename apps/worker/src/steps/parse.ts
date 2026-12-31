import { createHash } from "node:crypto";
import type { components } from "@starter/schemas/generated/api-service";
import type { JobRequestedEvent } from "@starter/schemas/workflows";
import { BlobNotFoundError } from "@starter/service-clients/blob-store";
import { parseBlobUri } from "@starter/service-clients/blob-uri";

type EvidenceBoundingBox = components["schemas"]["EvidenceBoundingBox"];

import { type WorkflowDeps, workflowContext } from "../deps.ts";
import { type StepOutcome, stepFail, stepOk } from "./outcome.ts";

export const MAX_DOCUMENT_TEXT_LENGTH = 200_000;
export const MAX_EVIDENCE_REFS = 50;

export interface ParsedDocumentOutput {
  readonly documentText: string;
  readonly evidenceRefs: readonly EvidenceBoundingBox[];
}

export async function parseStep(
  deps: WorkflowDeps,
  event: Pick<JobRequestedEvent, "tenantId" | "requesterId" | "documentBlobUri" | "documentSha256">,
): Promise<StepOutcome<ParsedDocumentOutput>> {
  let bytes: Uint8Array;
  try {
    bytes = await deps.blobStore.get(event.documentBlobUri);
  } catch (error: unknown) {
    if (error instanceof BlobNotFoundError) {
      return stepFail("DOCUMENT_UNAVAILABLE", error.message);
    }
    throw error;
  }

  const actualSha256 = createHash("sha256").update(bytes).digest("hex");
  if (actualSha256 !== event.documentSha256) {
    return stepFail(
      "DOCUMENT_HASH_MISMATCH",
      `Expected SHA-256 ${event.documentSha256} but got ${actualSha256}`,
    );
  }

  const { ext } = parseBlobUri(event.documentBlobUri);
  const parseResult = await deps.docService.parse(workflowContext(event), {
    bytes,
    extension: ext,
  });

  if (!parseResult.ok) {
    if (parseResult.error.retriable) {
      throw new Error(
        `Document service transient error (${parseResult.error.code}): ${parseResult.error.message}`,
      );
    }
    return stepFail("DOCUMENT_PARSE_FAILED", parseResult.error.message);
  }

  const evidence = parseResult.value.chunks.flatMap((chunk) => chunk.evidence);
  if (evidence.length === 0) {
    return stepFail("EVIDENCE_UNAVAILABLE", "Parsed document contains no evidence bounding boxes");
  }

  const documentText = parseResult.value.chunks.map((chunk) => chunk.text).join("\n");
  if (documentText.length > MAX_DOCUMENT_TEXT_LENGTH) {
    return stepFail(
      "DOCUMENT_TEXT_TOO_LONG",
      `Document text length ${documentText.length} exceeds limit ${MAX_DOCUMENT_TEXT_LENGTH}`,
    );
  }

  return stepOk({
    documentText,
    evidenceRefs: evidence.slice(0, MAX_EVIDENCE_REFS),
  });
}
