import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { SettingsPage } from "./Settings";
import { USER, mockApi, renderApp, signIn } from "@/test/utils";

const HEALTH = { "GET /health": { json: { status: "ok", mock_mode: false, environment: "production" } } };

describe("settings: email verification", () => {
  it("offers to send a confirmation email when the address is unconfirmed", async () => {
    signIn();
    const api = mockApi({
      ...HEALTH,
      "GET /api/v1/auth/me": { ...USER, email_verified: false },
      "POST /api/v1/auth/verify-email/request": { status: 202, json: { message: "If your address is not yet confirmed, a link has been sent." } },
    });
    renderApp(<SettingsPage />);
    await userEvent.click(await screen.findByRole("button", { name: "Send confirmation email" }));
    expect(await screen.findByText(/a link has been sent/i)).toBeInTheDocument();
    expect(api.count("POST /api/v1/auth/verify-email/request")).toBe(1);
  });

  it("shows a confirmed state without the resend button", async () => {
    signIn();
    mockApi({ ...HEALTH, "GET /api/v1/auth/me": { ...USER, email_verified: true } });
    renderApp(<SettingsPage />);
    expect(await screen.findByText("Your email address is confirmed.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Send confirmation email" })).not.toBeInTheDocument();
  });
});

describe("settings: security", () => {
  const ACTIVITY = [
    { event: "login", outcome: "ok", created_at: "2026-12-22T10:00:00Z", ip: "203.0.113.0" },
    { event: "login", outcome: "denied", created_at: "2026-12-22T09:00:00Z", ip: "203.0.113.0" },
  ];

  it("lists recent activity and marks failures", async () => {
    signIn();
    mockApi({ ...HEALTH, "GET /api/v1/auth/me": USER, "GET /api/v1/auth/me/activity": ACTIVITY });
    renderApp(<SettingsPage />);
    const list = await screen.findByTestId("security-activity");
    expect(list).toHaveTextContent("Sign-in");
    expect(list).toHaveTextContent("failed");
  });

  it("signs out everywhere and clears the local session", async () => {
    signIn();
    const api = mockApi({ ...HEALTH, "GET /api/v1/auth/me": USER, "GET /api/v1/auth/me/activity": [], "POST /api/v1/auth/logout-all": { status: 204 } });
    renderApp(<SettingsPage />, { url: "/settings", path: "/settings" });
    await userEvent.click(await screen.findByRole("button", { name: "Sign out everywhere" }));
    await waitFor(() => expect(api.count("POST /api/v1/auth/logout-all")).toBe(1));
    await waitFor(() => expect(localStorage.getItem("resolveai.access")).toBeNull());
  });

  it("asks the server for the data export", async () => {
    signIn();
    const api = mockApi({ ...HEALTH, "GET /api/v1/auth/me": USER, "GET /api/v1/auth/me/activity": [], "GET /api/v1/auth/me/export": { json: { format_version: 1 } } });
    URL.createObjectURL = (() => "blob:x") as typeof URL.createObjectURL;
    renderApp(<SettingsPage />);
    await userEvent.click(await screen.findByRole("button", { name: "Download my data" }));
    await waitFor(() => expect(api.count("GET /api/v1/auth/me/export")).toBe(1));
  });
});
