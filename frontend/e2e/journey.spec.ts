import { expect, test, type Page } from "@playwright/test";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));

// Labels carry a decorative required marker, so match on the label text prefix.
const field = (page: Page, text: string) => page.getByLabel(new RegExp(`^${text}\\b`));

const email = `e2e-${Date.now()}@example.com`;

test("register, file a complaint, investigate, approve and record a submission", async ({ page }) => {
  // --- landing and registration
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Investigate, document and track");
  await page.getByRole("link", { name: "Get started" }).click();
  await page.getByLabel("Full name").fill("Asha Rao");
  await field(page, "Email").fill(email);
  await field(page, "Password").fill("Passw0rd!x");
  await page.getByLabel("Confirm password").fill("Passw0rd!x");
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page).toHaveURL(/\/dashboard/);
  await expect(page.getByText("No complaints yet")).toBeVisible();
  await expect(page.getByText("Mock mode.")).toBeVisible();

  // --- wizard (validation blocks an empty first step)
  await page.getByRole("link", { name: "Start your first complaint" }).click();
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page.getByText("Give the complaint a short title")).toBeVisible();
  await field(page, "Complaint title").fill("Refund refused for faulty headphones");
  await field(page, "Company").fill("Acme Electronics Pvt Ltd");
  await field(page, "Category").selectOption("defective_product");
  await field(page, "Product or service").fill("Wireless headphones");
  await page.getByRole("button", { name: "Continue" }).click();
  await page.locator("#description").fill("The headphones stopped working within a week of delivery and the company refused my refund request.");
  await page.getByLabel("Order or booking reference").fill("OD123456789");
  await page.getByLabel("Amount paid (Rs)").fill("4999");
  await field(page, "Transaction date").fill("2025-01-15");
  await page.getByRole("button", { name: "Continue" }).click();
  await page.getByRole("button", { name: "Continue" }).click(); // earlier contact is optional
  await page.getByLabel("Outcome you want").fill("Full refund of Rs 4,999");
  await page.getByRole("button", { name: "Continue" }).click();
  await page.locator("#evidence-input").setInputFiles(path.join(here, "fixtures/invoice.txt"));
  await expect(page.getByText("invoice.txt")).toBeVisible();
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page.locator("dd", { hasText: "Refund refused for faulty headphones" })).toBeVisible();
  await page.getByRole("button", { name: "Create and investigate" }).click();

  // --- investigation workspace shows real results
  await expect(page).toHaveURL(/\/investigation$/);
  await expect(page.getByText("Your draft is ready for review")).toBeVisible({ timeout: 30_000 });
  await expect(page.getByRole("list", { name: "Agent progress" })).toContainText("Complaint drafting");
  await page.getByRole("tab", { name: "Policies" }).click();
  await expect(page.getByText("demo content from the mock search provider")).toBeVisible();
  await page.getByRole("tab", { name: "Route" }).click();
  await expect(page.getByText("Company customer support").first()).toBeVisible();

  // --- builder: approval is a deliberate, confirmed step
  await page.getByRole("link", { name: /Review the draft/ }).click();
  await expect(page.getByRole("heading", { name: "Complaint builder" })).toBeVisible();
  await expect(page.locator("#draft-text")).toContainText("Acme Electronics Pvt Ltd");
  await page.getByRole("button", { name: "Approve draft" }).click();
  await expect(page.getByText("It does not send anything to the company or a portal.")).toBeVisible();
  await page.getByRole("dialog").getByRole("button", { name: "Approve draft" }).click();
  await expect(page.getByText(/How to file:/)).toBeVisible({ timeout: 30_000 });

  // --- user records their own submission
  await page.getByRole("button", { name: "Record my submission" }).click();
  await expect(page.getByText("Enter the reference or acknowledgement number")).toBeVisible();
  await page.getByLabel("Reference or acknowledgement number").fill("ACME-REF-1001");
  await page.getByRole("button", { name: "Record my submission" }).click();
  await expect(page.getByText("Submission recorded")).toBeVisible();

  // --- tracker and complaint list reflect the outcome
  const sidebar = page.getByRole("navigation", { name: "Primary" });
  await sidebar.getByRole("link", { name: "Resolution tracker" }).click();
  await expect(page).toHaveURL(/\/tracker/);
  await expect(page.getByRole("heading", { name: "Resolution tracker" })).toBeVisible();
  await expect(page.getByText("ACME-REF-1001")).toBeVisible();
  await sidebar.getByRole("link", { name: "My complaints" }).click();
  await expect(page).toHaveURL(/\/complaints$/);
  await expect(page.getByRole("link", { name: "Refund refused for faulty headphones" })).toBeVisible();
});

test("protected pages redirect to sign in, and bad credentials are reported", async ({ page }) => {
  await page.goto("/dashboard");
  await expect(page).toHaveURL(/\/login/);
  await field(page, "Email").fill("nobody@example.com");
  await field(page, "Password").fill("wrong-password1");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("alert")).toBeVisible();
  await expect(page).toHaveURL(/\/login/);
});
