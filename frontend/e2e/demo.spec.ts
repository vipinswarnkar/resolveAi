import { expect, test, type Page } from "@playwright/test";
import path from "node:path";

// Drives the PUBLIC DEMO exactly as a recruiter would. It needs a backend started with DEMO_MODE=true and MOCK_MODE=true
// (see docs/FREE_DEMO_DEPLOYMENT.md); run with E2E_DEMO=1. Set SCREENSHOT_DIR to also save the README screenshots.
test.skip(!process.env.E2E_DEMO, "needs a DEMO_MODE backend: run with E2E_DEMO=1");

const shots = process.env.SCREENSHOT_DIR;
async function snap(page: Page, name: string) {
  if (shots) await page.screenshot({ path: path.join(shots, `${name}.png`) });
}

/** Collect everything a user would call "broken": page errors, console errors and failed API calls. */
const emptyAnswers = new Set<string>();
function watch(page: Page) {
  const problems: string[] = [];
  page.on("pageerror", (e) => problems.push(`pageerror: ${e.message}`));
  page.on("console", (m) => {
    if (m.type() !== "error") return;
    // the browser logs one console error per HTTP 4xx; the app's own expected "nothing here yet" answers are checked below
    if (/Failed to load resource: the server responded with a status of 404/.test(m.text())) return;
    problems.push(`console: ${m.text()}`);
  });
  page.on("response", (r) => {
    const u = new URL(r.url());
    if (!u.pathname.startsWith("/api/") && u.pathname !== "/health") return;
    // "no draft yet / no submission yet / no investigation yet" are normal 404s the UI turns into empty states
    if (r.status() === 404 && /\/(draft|drafts|submission|investigation)$/.test(u.pathname)) { emptyAnswers.add(u.pathname.replace(/[0-9a-f-]{36}/, ":id")); return; }
    if (r.status() >= 400) problems.push(`${r.status()} ${r.request().method()} ${u.pathname}`);
  });
  return problems;
}

test("Explore Live Demo: guest session, eight-agent investigation, approval, tracker, reset", async ({ page }) => {
  const problems = watch(page);
  await page.setViewportSize({ width: 1280, height: 860 });

  // --- landing page offers the demo, with no sign-up wall
  await page.goto("/");
  const cta = page.getByRole("link", { name: /Explore Live Demo/ }).first();
  await expect(cta).toBeVisible();
  await snap(page, "01-landing");
  await cta.click();
  await expect(page).toHaveURL(/\/demo$/);
  await expect(page.getByText("Running for real")).toBeVisible();
  await snap(page, "02-choose-sample");

  // --- guest session: no registration, sample complaint and evidence are already there
  await page.getByRole("button", { name: "Start with this complaint" }).first().click();
  await expect(page).toHaveURL(/\/complaints\/[0-9a-f-]+$/);
  await expect(page.getByText("Live demo (guest).")).toBeVisible();
  await snap(page, "03-sample-complaint");
  await page.getByRole("tab", { name: /Evidence \(2\)/ }).click();
  await expect(page.getByText("invoice.txt")).toBeVisible();
  await expect(page.getByText("support_reply.txt")).toBeVisible();
  await expect(page.getByRole("link", { name: "Settings" })).toHaveCount(0);   // no password or account deletion for guests

  // --- the guided tour starts with nothing done
  await page.getByRole("link", { name: "Guided tour" }).click();
  await expect(page.getByRole("heading", { name: /Guided tour/ })).toBeVisible();
  await expect(page.getByLabel("Done")).toHaveCount(0);
  await snap(page, "04-guided-tour");
  await page.getByRole("link", { name: /Start the investigation/ }).click();

  // --- real workflow: the pipeline is read from the server, and ends at the approval gate
  await page.getByRole("button", { name: "Start investigation" }).click();
  await expect(page.getByText("Your draft is ready for review")).toBeVisible({ timeout: 60_000 });
  const pipeline = page.getByRole("list", { name: "Agent progress" });
  for (const agent of ["Intake", "Evidence intelligence", "Policy research", "Consumer rights", "Eligibility and routing", "Complaint drafting"]) {
    await expect(pipeline).toContainText(agent);
  }
  await expect(pipeline.getByText(/Done · \d/).first()).toBeVisible();                 // durations are shown
  await expect(pipeline.getByText("Filing and tracking").locator("..").locator("..")).toContainText("Waiting"); // not before approval
  await expect(page.getByText("Simulated").first()).toBeVisible();
  await snap(page, "05-investigation");
  await page.getByRole("tab", { name: "Rights" }).click();
  await expect(page.getByText(/needs verification/i).first()).toBeVisible();
  await snap(page, "06-consumer-rights");
  await page.getByRole("tab", { name: "Route" }).click();
  await expect(page.getByText("National Consumer Helpline").first()).toBeVisible();
  await snap(page, "07-routing");
  await page.getByRole("tab", { name: "Policies" }).click();
  await expect(page.getByText("demo content from the mock search provider")).toBeVisible();

  // --- editable draft and the explicit approval step
  await page.getByRole("link", { name: /Review the draft/ }).click();
  await expect(page.getByRole("heading", { name: "Complaint builder" })).toBeVisible();
  const draft = page.locator("#draft-text");
  await expect(draft).toContainText("Acme Electronics Pvt Ltd");
  await draft.fill((await draft.inputValue()) + "\n\nPlease also confirm in writing when the refund will be credited.");
  await page.getByRole("button", { name: "Save as new version" }).click();
  await expect(page.getByText(/version 2|v2/i).first()).toBeVisible();
  await snap(page, "08-draft");
  await page.getByRole("button", { name: "Approve draft" }).click();
  await expect(page.getByText("It does not send anything to the company or a portal.")).toBeVisible();
  await page.getByRole("dialog").getByRole("button", { name: "Approve draft" }).click();
  await expect(page.getByText(/How to file:/)).toBeVisible({ timeout: 30_000 });
  await snap(page, "09-approved-filing-guidance");

  // --- tracker: guided filing, and nothing claims the complaint was filed
  await page.getByRole("navigation", { name: "Primary" }).getByRole("link", { name: "Resolution tracker" }).click();
  await expect(page.getByRole("heading", { name: "Resolution tracker" })).toBeVisible();
  await expect(page.getByText(/ready to file/i).first()).toBeVisible();
  await snap(page, "10-tracker");
  await page.getByRole("navigation", { name: "Primary" }).getByRole("link", { name: "Dashboard" }).click();
  await expect(page.getByRole("heading", { name: /Welcome, Demo/ })).toBeVisible();
  await snap(page, "11-dashboard");

  // --- tour now shows every step done, from real state
  await page.getByRole("link", { name: "Guided tour" }).click();
  await expect(page.getByLabel("Done")).toHaveCount(5);

  // --- reset: everything the guest made is gone, the starting sample is back
  page.once("dialog", (d) => d.accept());
  await page.getByRole("button", { name: "Reset demo data" }).click();
  await expect(page).toHaveURL(/\/complaints\/[0-9a-f-]+$/);
  await page.getByRole("navigation", { name: "Primary" }).getByRole("link", { name: "My complaints" }).click();
  await expect(page.getByRole("link", { name: /Refund rejected for headphones/ })).toHaveCount(1);
  await expect(page.getByRole("row", { name: /Refund rejected.*Draft/ })).toBeVisible();   // back to the unprocessed sample

  // --- leaving the demo returns to the landing page and ends the session
  await page.getByRole("button", { name: "Leave demo" }).click();
  await expect(page).toHaveURL(/\/$/);
  await page.goto("/dashboard");
  await expect(page).toHaveURL(/\/login/);

  console.log("expected 'nothing here yet' answers:", [...emptyAnswers].join(", "));
  expect(problems, problems.join("\n")).toEqual([]);
});

test("a page refresh on any route still works, and guests cannot reach admin or other people's data", async ({ page }) => {
  const problems = watch(page);
  await page.goto("/demo");
  await page.getByRole("button", { name: "Start with this complaint" }).first().click();
  await expect(page).toHaveURL(/\/complaints\/[0-9a-f-]+$/);
  const url = page.url();
  await page.reload();
  await expect(page.getByText("Live demo (guest).")).toBeVisible();
  expect(page.url()).toBe(url);
  await page.goto("/admin");
  await expect(page).toHaveURL(/\/dashboard$/);                      // non-admins are bounced
  await page.goto("/complaints/00000000-0000-0000-0000-000000000000");
  await expect(page.getByText(/not found/i).first()).toBeVisible();
  await page.goto("/no-such-page");
  await expect(page.getByText("Page not found")).toBeVisible();
  expect(problems.filter((p) => !/404 GET \/api\/v1\/complaints\/0{8}/.test(p)), problems.join("\n")).toEqual([]);
});

test("mobile layout: no horizontal scrolling on the landing, demo and workspace pages", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 });
  const overflow = () => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  await page.goto("/");
  expect(await overflow()).toBeLessThanOrEqual(1);
  await snap(page, "12-mobile-landing");
  await page.goto("/demo");
  await expect(page.getByRole("button", { name: "Start with this complaint" }).first()).toBeVisible();
  expect(await overflow()).toBeLessThanOrEqual(1);
  await page.getByRole("button", { name: "Start with this complaint" }).first().click();
  await expect(page.getByText("Live demo (guest).")).toBeVisible();
  expect(await overflow()).toBeLessThanOrEqual(1);
  await snap(page, "13-mobile-workspace");
  await page.getByRole("button", { name: "Open menu" }).click();
  await expect(page.getByRole("navigation", { name: "Primary" }).last()).toBeVisible();
});
