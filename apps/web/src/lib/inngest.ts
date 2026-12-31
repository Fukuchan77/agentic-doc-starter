import {
  JOB_APPROVAL_DECIDED_EVENT,
  JOB_REQUESTED_EVENT,
  type JobApprovalDecidedEvent,
  type JobRequestedEvent,
} from "@starter/schemas/workflows";
import { Inngest } from "inngest";

export interface InngestEventPayload {
  readonly id: string;
  readonly name: string;
  readonly data: unknown;
}

export interface InngestSender {
  send(event: InngestEventPayload): Promise<unknown>;
}

export function createInngestSender(client?: Inngest): InngestSender {
  const instance = client ?? new Inngest({ id: "agentic-doc-starter" });
  return {
    send(event) {
      return instance.send(event);
    },
  };
}

export async function sendJobRequested(
  sender: InngestSender,
  data: JobRequestedEvent,
): Promise<void> {
  await sender.send({
    id: `job-requested:${data.jobId}`,
    name: JOB_REQUESTED_EVENT,
    data,
  });
}

export async function sendApprovalDecided(
  sender: InngestSender,
  data: JobApprovalDecidedEvent,
): Promise<void> {
  await sender.send({
    id: `approval-decided:${data.jobId}`,
    name: JOB_APPROVAL_DECIDED_EVENT,
    data,
  });
}
