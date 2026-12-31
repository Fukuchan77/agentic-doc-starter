import {
  JOB_APPROVAL_DECIDED_EVENT,
  JOB_REQUESTED_EVENT,
  JobApprovalDecidedEventSchema,
  JobRequestedEventSchema,
} from "@starter/schemas/workflows";
import { eventType, Inngest } from "inngest";

export const jobRequestedEvent = eventType(JOB_REQUESTED_EVENT, {
  schema: JobRequestedEventSchema,
});

export const jobApprovalDecidedEvent = eventType(JOB_APPROVAL_DECIDED_EVENT, {
  schema: JobApprovalDecidedEventSchema,
});

export const inngest = new Inngest({
  id: "agentic-doc-starter",
});
