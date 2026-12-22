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

describe("settings: two-step verification", () => {
  const base = { ...HEALTH, "GET /api/v1/auth/me": USER, "GET /api/v1/auth/me/activity": [] };

  it("walks through setup: password, secret, first code, one-time recovery codes", async () => {
    signIn();
    const api = mockApi({
      ...base,
      "GET /api/v1/auth/mfa": { enabled: false, recovery_codes_left: 0 },
      "POST /api/v1/auth/mfa/setup": { secret: "JBSWY3DPEHPK3PXP", otpauth_uri: "otpauth://totp/ResolveAI:a@b.c?secret=JBSWY3DPEHPK3PXP&issuer=ResolveAI", issuer: "ResolveAI" },
      "POST /api/v1/auth/mfa/enable": { recovery_codes: ["abcde-fghjk", "mnpqr-stuvw"] },
    });
    renderApp(<SettingsPage />);
    await userEvent.click(await screen.findByRole("button", { name: "Set up two-step verification" }));
    await userEvent.type(screen.getByLabelText("Confirm your password"), "Passw0rd!x");
    await userEvent.click(screen.getByRole("button", { name: "Continue" }));
    expect(await screen.findByTestId("mfa-secret")).toHaveTextContent("JBSWY3DPEHPK3PXP");
    const turnOn = screen.getByRole("button", { name: "Turn on" });
    expect(turnOn).toBeDisabled();
    await userEvent.type(screen.getByLabelText("6-digit code"), "123456");
    await userEvent.click(turnOn);
    expect(await screen.findByText("Save your recovery codes now")).toBeInTheDocument();
    expect(screen.getByRole("list", { name: "Recovery codes" })).toHaveTextContent("abcde-fghjk");
    expect(api.calls.find((c) => c.key === "POST /api/v1/auth/mfa/setup")?.body).toEqual({ password: "Passw0rd!x" });
    expect(api.calls.find((c) => c.key === "POST /api/v1/auth/mfa/enable")?.body).toEqual({ code: "123456" });
    await userEvent.click(screen.getByRole("button", { name: "I have saved them" }));
    expect(screen.queryByText("abcde-fghjk")).not.toBeInTheDocument();
  });

  it("shows a wrong first code and keeps the user on the setup step", async () => {
    signIn();
    mockApi({
      ...base,
      "GET /api/v1/auth/mfa": { enabled: false, recovery_codes_left: 0 },
      "POST /api/v1/auth/mfa/setup": { secret: "JBSWY3DPEHPK3PXP", otpauth_uri: "otpauth://totp/x?secret=JBSWY3DPEHPK3PXP", issuer: "ResolveAI" },
      "POST /api/v1/auth/mfa/enable": { status: 422, json: { error: { code: "validation_error", message: "That code is not correct. Check your authenticator app and try again." } } },
    });
    renderApp(<SettingsPage />);
    await userEvent.click(await screen.findByRole("button", { name: "Set up two-step verification" }));
    await userEvent.type(screen.getByLabelText("Confirm your password"), "Passw0rd!x");
    await userEvent.click(screen.getByRole("button", { name: "Continue" }));
    await userEvent.type(await screen.findByLabelText("6-digit code"), "000000");
    await userEvent.click(screen.getByRole("button", { name: "Turn on" }));
    expect(await screen.findByText(/That code is not correct/)).toBeInTheDocument();
    expect(screen.getByTestId("mfa-secret")).toBeInTheDocument();
  });

  it("when on, shows the recovery-code count and turns off with password and code", async () => {
    signIn();
    const api = mockApi({
      ...base,
      "GET /api/v1/auth/mfa": { enabled: true, recovery_codes_left: 2 },
      "POST /api/v1/auth/mfa/disable": { status: 204, json: null },
    });
    renderApp(<SettingsPage />);
    expect(await screen.findByText(/2 recovery codes left/)).toBeInTheDocument();
    expect(screen.getByText(/Consider generating new ones/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Turn off" }));
    const submit = screen.getByRole("button", { name: "Turn off" });
    expect(submit).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Password"), "Passw0rd!x");
    await userEvent.type(screen.getByLabelText("Authenticator or recovery code"), "654321");
    await userEvent.click(submit);
    await waitFor(() => expect(api.count("POST /api/v1/auth/mfa/disable")).toBe(1));
    expect(api.calls.find((c) => c.key === "POST /api/v1/auth/mfa/disable")?.body).toEqual({ password: "Passw0rd!x", code: "654321" });
  });
});
