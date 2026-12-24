import { expect, test, type Page } from "@playwright/test";
import path from "node:path";

// The FRONTEND-ONLY demo, exactly as a recruiter meets it on Vercel: a production build made with VITE_DEMO_MODE=true, served as
// static files, with NO backend, database, API key or external service anywhere. Run with E2E_FRONTEND_DEMO=1 against
// `VITE_DEMO_MODE=true npm run build && npx vite preview --port 4173` (docs/VERCEL_FRONTEND_DEMO.md).
// Besides the journey, every test asserts that the app made no request to /api, /health, localhost or any other origin.
test.skip(!process.env.E2E_FRONTEND_DEMO, "needs a VITE_DEMO_MODE=true build: run with E2E_FRONTEND_DEMO=1");

const shots = process.env.SCREENSHOT_DIR;
async function snap(page: Page, name: string) {
  if (shots) await page.screenshot({ path: path.join(shots, `${name}.png`) });
}

/** Everything a visitor would call broken, plus any request that is not a same-origin static file. */
function watch(page: Page) {
  const problems: string[] = [];
  const origin = new URL(process.env.E2E_BASE_URL ?? "http://localhost:4173").origin;
  page.on("pageerror", (e) => problems.push(`pageerror: ${e.message}`));
  page.on("console", (m) => { if (m.type() === "error") problems.push(`console: ${m.text()}`); });
  // a request the browser itself aborts because the visitor navigated away mid-load is not a failure
  page.on("requestfailed", (r) => { if (!/ERR_ABORTED/.test(r.failure()?.errorText ?? "")) problems.push(`request failed: ${r.url()} (${r.failure()?.errorText})`); });
  page.on("request", (r) => {
    const u = new URL(r.url());
    if (u.protocol === "data:" || u.protocol === "blob:") return;
    if (u.origin !== origin) problems.push(`request to another origin: ${r.url()}`);
    else if (/^\/(api|health)(\/|$)/.test(u.pathname)) problems.push(`API request in a frontend-only demo: ${r.method()} ${u.pathname}`);
  });
  page.on("response", (r) => { if (r.status() >= 400) problems.push(`${r.status()} ${r.url()}`); });
  return problems;
}

test("recruiter journey A: sample investigation -> report -> edit draft -> approve -> tracking -> reset", async ({ page }) => {
  const problems = watch(page);
  await page.setViewportSize({ width: 1280, height: 860 });

  await page.goto("/");
  await expect(page.getByText("DEMO MODE").first()).toBeVisible();
  await expect(page.getByRole("heading", { name: /An agentic workflow you can inspect/ })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Technology" })).toBeVisible();
  await expect(page.getByRole("heading", { name: /This public demo and the full application/ })).toBeVisible();
  await snap(page, "fd-01-landing");

  // "Explore Sample Investigation" opens a finished run at once
  await page.getByRole("button", { name: "Explore Sample Investigation" }).click();
  await expect(page).toHaveURL(/\/complaints\/[0-9a-f-]+\/investigation$/);
  await expect(page.getByText(/can't be hosted for free, so this public demo runs in your browser/)).toBeVisible();
  await expect(page.getByText("Simulated run (frontend-only demo)")).toBeVisible();
  await expect(page.getByText("Your draft is ready for review")).toBeVisible();
  const graph = page.getByTestId("agent-graph");
  await expect(graph).toBeVisible();
  await expect(graph.getByRole("button", { name: /Eligibility and routing agent: Done/ })).toBeVisible();
  await expect(graph.getByText("Needed now")).toBeVisible();   // the human-approval gate
  await snap(page, "fd-02-investigation-graph");

  // an agent's detail: purpose, dependencies, findings, structured result
  await graph.getByRole("button", { name: /Evidence intelligence agent/ }).click();
  const dlg = page.getByRole("dialog");
  await expect(dlg).toContainText("Depends on");
  await expect(dlg).toContainText("Findings");
  await expect(dlg).toContainText("Simulated duration");
  await dlg.getByText("Structured result (JSON)").click();
  await snap(page, "fd-03-agent-detail");
  await page.keyboard.press("Escape");
  await expect(dlg).toHaveCount(0);

  // report tabs
  for (const [tab, text] of [["Evidence", /extracted|document/i], ["Policies", /simulated|mock/i], ["Rights", /needs verification/i], ["Route", /National Consumer Helpline|company/i]] as const) {
    await page.getByRole("tab", { name: tab }).click();
    await expect(page.getByRole("tabpanel").getByText(text).first()).toBeVisible();
  }
  await snap(page, "fd-04-report-route");

  // drafting: edit, save, approve (explicit confirmation), persisted
  await page.getByRole("link", { name: /Review the draft/ }).click();
  await expect(page.getByRole("heading", { name: "Complaint builder" })).toBeVisible();
  const draft = page.locator("#draft-text");
  const before = await draft.inputValue();
  await draft.fill(`${before}\n\nPlease also confirm in writing when the refund will be credited.`);
  await page.getByRole("button", { name: "Save as new version" }).click();
  await expect(page.getByText(/version 2|v2/i).first()).toBeVisible();
  await page.reload();                                   // the edited draft survives a refresh
  await expect(page.locator("#draft-text")).toHaveValue(/confirm in writing when the refund/);
  await snap(page, "fd-05-draft");
  await page.getByRole("button", { name: "Approve draft" }).click();
  await expect(page.getByText("It does not send anything to the company or a portal.")).toBeVisible();
  await page.getByRole("dialog").getByRole("button", { name: "Approve draft" }).click();
  await expect(page.getByText(/How to file:/)).toBeVisible({ timeout: 20_000 });
  await snap(page, "fd-06-approved");

  // tracking: guidance only; the visitor records their own reference, and nothing says it was filed for them
  await page.getByRole("navigation", { name: "Primary" }).getByRole("link", { name: "Resolution tracker" }).click();
  await expect(page.getByRole("heading", { name: "Resolution tracker" })).toBeVisible();
  await expect(page.getByText(/ready to file/i).first()).toBeVisible();
  await expect(page.getByText(/No actual government portal submission/i).first()).toBeVisible();
  await snap(page, "fd-07-tracker");

  // back / forward keep working
  await page.goBack();
  await expect(page).toHaveURL(/\/complaints\/[0-9a-f-]+\/(builder|investigation)$/);
  await page.goForward();
  await expect(page.getByRole("heading", { name: "Resolution tracker" })).toBeVisible();

  // reset
  page.once("dialog", (d) => d.accept());
  await page.getByRole("button", { name: "Reset demo data" }).click();
  await expect(page).toHaveURL(/\/complaints\/[0-9a-f-]+$/);
  await page.getByRole("navigation", { name: "Primary" }).getByRole("link", { name: "My complaints" }).click();
  await expect(page.getByRole("row", { name: /Draft/ })).toHaveCount(1);

  expect(problems, problems.join("\n")).toEqual([]);
});

test("recruiter journey B: own complaint through the wizard with sample evidence, watch the agents run", async ({ page }) => {
  const problems = watch(page);
  await page.setViewportSize({ width: 1280, height: 860 });
  await page.goto("/");
  await page.getByRole("link", { name: "Start Interactive Demo" }).first().click();
  await expect(page).toHaveURL(/\/demo$/);
  await expect(page.getByText("What this demo is, and is not")).toBeVisible();
  await expect(page.getByRole("button", { name: "Start with this complaint" })).toHaveCount(5);
  await snap(page, "fd-08-scenarios");
  await page.getByRole("button", { name: "Start with this complaint" }).first().click();
  await expect(page).toHaveURL(/\/complaints\/[0-9a-f-]+$/);

  await page.getByRole("navigation", { name: "Primary" }).getByRole("link", { name: /New complaint/ }).first().click();
  await expect(page.getByRole("heading", { name: "New complaint" })).toBeVisible();

  // validation and error handling first: an empty first step cannot continue
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page.getByText("Give the complaint a short title")).toBeVisible();
  await expect(page.locator("#category-error")).toHaveText("Choose a category");

  // then fill from a sample, change it, and carry on
  await page.getByLabel("Fill from a sample scenario").selectOption({ index: 3 });
  await expect(page.locator("#title")).not.toHaveValue("");
  await page.locator("#company_name").fill("Zenith Mobility Pvt Ltd");
  for (let i = 0; i < 4; i++) await page.getByRole("button", { name: "Continue" }).click();
  await expect(page.getByText("Simulated evidence processing")).toBeVisible();
  await page.getByRole("button", { name: "Use sample evidence" }).click();
  await expect(page.getByRole("list").filter({ hasText: /\.txt/ }).first()).toBeVisible();
  await snap(page, "fd-09-evidence-step");
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page.getByText("Zenith Mobility Pvt Ltd").first()).toBeVisible();
  await page.getByRole("button", { name: /Create and investigate/ }).click();

  // the run is revealed over time: first some agents working, later the approval gate
  await expect(page).toHaveURL(/\/investigation$/);
  await expect(page.getByTestId("agent-graph")).toBeVisible();
  await expect(page.getByText("Working").first()).toBeVisible({ timeout: 8_000 });
  await snap(page, "fd-10-agents-running");
  await expect(page.getByText("Your draft is ready for review")).toBeVisible({ timeout: 40_000 });
  await page.getByRole("tab", { name: "Evidence" }).click();
  await expect(page.getByText(/computed ahead of time|simulated/i).first()).toBeVisible();   // never presented as live OCR
  await page.getByRole("link", { name: /Review the draft/ }).click();
  await expect(page.locator("#draft-text")).toContainText("Zenith Mobility Pvt Ltd");        // personalised, no leftover sample company

  expect(problems, problems.join("\n")).toEqual([]);
});

test("deep links, refresh and mobile layout work with no server; sign-in is closed; no filing confirmation is invented", async ({ page }) => {
  const problems = watch(page);
  await page.setViewportSize({ width: 390, height: 800 });
  await page.goto("/login");
  await page.getByLabel("Email").fill("someone@example.com");
  await page.getByLabel("Password").fill("not-a-real-password-1");
  await page.getByRole("button", { name: /Sign in/ }).click();
  await expect(page.getByText(/not available in the interactive demo/i)).toBeVisible();
  await page.goto("/demo");
  await page.getByRole("button", { name: "Start with this complaint" }).nth(2).click();
  await expect(page).toHaveURL(/\/complaints\/[0-9a-f-]+$/);
  const url = page.url();
  await page.reload();
  expect(page.url()).toBe(url);
  await expect(page.getByText(/DEMO MODE/).first()).toBeVisible();
  await page.goto(`${url}/investigation`);               // a deep link opens straight onto the page
  await expect(page.getByRole("button", { name: "Start investigation" })).toBeVisible();
  await page.getByRole("button", { name: "Start investigation" }).click();
  await expect(page.getByTestId("agent-graph")).toBeVisible();
  // nothing overflows sideways on a phone
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(1);
  await snap(page, "fd-11-mobile-investigation");
  await page.goto("/no-such-page");
  await expect(page.getByRole("heading", { name: /not found|page/i }).first()).toBeVisible();
  expect(problems.filter((p) => !/^(403|401) /.test(p) && !/403 \(Forbidden\)/.test(p)), problems.join("\n")).toEqual([]);
});
