import { type BrowserContext, expect, type Locator, type Page, test } from "@playwright/test";
import { makePdf } from "../../worker/tests/integration/fixtures/make-pdf";

const RUN_TENANT = `tenant-e2e-${Date.now()}`;
const REQUESTER = "requester-e2e";
const APPROVER = "approver-e2e";
const WORKFLOW_TIMEOUT_MS = 180_000;
const INVOICE = {
  name: "invoice.pdf",
  mimeType: "application/pdf",
  buffer: Buffer.from(makePdf({ pages: 1, text: "E2E invoice total 110000" })),
};

test.describe.configure({ timeout: WORKFLOW_TIMEOUT_MS + 60_000 });

async function switchIdentity(page: Page, actorId: string, roles: string): Promise<void> {
  await page.goto("/dev/identity");
  await page.getByLabel("テナント ID").fill(RUN_TENANT);
  await page.getByLabel("利用者 ID").fill(actorId);
  await page.getByLabel("ロール（カンマ区切り: requester, approver）").fill(roles);
  await page.getByRole("button", { name: "利用者を切り替え" }).click();
  await expect(page.getByText("開発用利用者を切り替えました。")).toBeVisible();
}

function statusPanel(page: Page): Locator {
  return page.locator('section[aria-live="polite"]');
}

function approvalRow(page: Page, jobId: string): Locator {
  return page.getByRole("article").filter({ hasText: jobId });
}

async function waitForAwaitingApproval(page: Page): Promise<string> {
  await expect(page).toHaveURL(/\/jobs\/[0-9a-f-]{36}$/);
  await expect(statusPanel(page)).toContainText("承認待ち", { timeout: WORKFLOW_TIMEOUT_MS });
  return new URL(page.url()).pathname.split("/").at(-1) ?? "";
}

async function submitInvoice(page: Page): Promise<string> {
  await page.goto("/");
  await page.getByLabel("証憑ファイル").setInputFiles(INVOICE);
  await page.getByLabel("小計（10 進文字列）").fill("100000");
  await page.getByLabel("消費税（10 進文字列）").fill("10000");
  await page.getByLabel("合計（10 進文字列）").fill("110000");
  await page.getByRole("button", { name: "ジョブを起票" }).click();
  return waitForAwaitingApproval(page);
}

async function expectJobStatus(page: Page, jobId: string, label: string): Promise<void> {
  await page.goto(`/jobs/${jobId}`);
  await expect(statusPanel(page)).toContainText(label, { timeout: 60_000 });
}

/** Record the HTTP status of every decision request sent from any tab. */
function recordDecisions(context: BrowserContext): number[] {
  const statuses: number[] = [];
  context.on("response", (response) => {
    if (response.url().endsWith("/decision")) {
      statuses.push(response.status());
    }
  });
  return statuses;
}

/** Move focus with the Tab key only, the way a keyboard user reaches a control. */
async function tabTo(page: Page, target: Locator): Promise<void> {
  await expect(target).toBeVisible();
  for (let presses = 0; presses < 60; presses++) {
    if (await target.evaluate((element) => element === document.activeElement)) {
      return;
    }
    await page.keyboard.press("Tab");
  }
  throw new Error("Control is not reachable with the Tab key");
}

test("blocks self-approval, then completes after another approver approves", async ({ page }) => {
  await switchIdentity(page, REQUESTER, "requester,approver");
  const jobId = await submitInvoice(page);

  await page.goto("/approvals");
  const ownRow = approvalRow(page, jobId);
  await expect(ownRow).toContainText("起票者本人は承認できません");
  await expect(ownRow.getByRole("button", { name: "承認" })).toBeDisabled();
  await expect(ownRow.getByRole("button", { name: "却下" })).toBeDisabled();

  await switchIdentity(page, APPROVER, "approver");
  await page.goto("/approvals");
  const row = approvalRow(page, jobId);
  await expect(row).toContainText("110000");
  await expect(row).toContainText("E2E invoice total 110000");
  await row.getByRole("button", { name: "承認" }).click();
  await expect(row).toHaveCount(0);
  await expectJobStatus(page, jobId, "完了");
});

test("shows the rejected state after an approver rejects", async ({ page }) => {
  await switchIdentity(page, REQUESTER, "requester");
  const jobId = await submitInvoice(page);

  await switchIdentity(page, APPROVER, "approver");
  await page.goto("/approvals");
  const row = approvalRow(page, jobId);
  await row.getByLabel("コメント（任意・1000 文字まで）").fill("金額を確認してください");
  await row.getByRole("button", { name: "却下" }).click();
  await expect(row).toHaveCount(0);
  await expectJobStatus(page, jobId, "却下");
});

test("records one decision when the same approval is sent twice", async ({ page, context }) => {
  const decisions = recordDecisions(context);
  await switchIdentity(page, REQUESTER, "requester");
  const jobId = await submitInvoice(page);

  await switchIdentity(page, APPROVER, "approver");
  await page.goto("/approvals");
  const secondTab = await context.newPage();
  await secondTab.goto("/approvals");
  const staleRow = approvalRow(secondTab, jobId);
  await expect(staleRow).toBeVisible();

  const row = approvalRow(page, jobId);
  await row.getByRole("button", { name: "承認" }).dblclick();
  await expect(row).toHaveCount(0);

  await staleRow.getByRole("button", { name: "承認" }).click();
  await expect(staleRow.getByRole("alert")).toContainText("already used");

  expect(decisions.filter((status) => status === 200)).toHaveLength(1);
  expect(decisions.filter((status) => status !== 200).every((status) => status === 409)).toBe(true);
  expect(decisions.at(-1)).toBe(409);
  await expectJobStatus(page, jobId, "完了");
});

test("supports the whole flow with the keyboard only", async ({ page }) => {
  await switchIdentity(page, REQUESTER, "requester");
  await page.goto("/");
  await tabTo(page, page.getByLabel("証憑ファイル"));
  const [chooser] = await Promise.all([
    page.waitForEvent("filechooser"),
    page.keyboard.press("Enter"),
  ]);
  await chooser.setFiles(INVOICE);
  for (const [label, amount] of [
    ["小計（10 進文字列）", "100000"],
    ["消費税（10 進文字列）", "10000"],
    ["合計（10 進文字列）", "110000"],
  ] as const) {
    await tabTo(page, page.getByLabel(label));
    await page.keyboard.type(amount);
  }
  await tabTo(page, page.getByRole("button", { name: "ジョブを起票" }));
  await page.keyboard.press("Enter");
  const jobId = await waitForAwaitingApproval(page);

  await switchIdentity(page, APPROVER, "approver");
  await page.goto("/");
  await tabTo(page, page.getByRole("link", { name: "承認待ち" }));
  await page.keyboard.press("Enter");
  const row = approvalRow(page, jobId);
  await tabTo(page, row.getByRole("button", { name: "承認" }));
  await page.keyboard.press("Enter");
  await expect(row).toHaveCount(0);
  await expectJobStatus(page, jobId, "完了");
});
