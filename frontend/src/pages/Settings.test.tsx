import { screen } from "@testing-library/react";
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
