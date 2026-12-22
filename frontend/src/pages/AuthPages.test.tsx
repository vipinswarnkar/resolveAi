import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { ForgotPasswordPage, LoginPage, RegisterPage, ResetPasswordPage, VerifyEmailPage, passwordSchema } from "./AuthPages";
import { USER, mockApi, renderApp, signIn } from "@/test/utils";
import { ProtectedRoute } from "@/auth/ProtectedRoute";
import { Route, Routes } from "react-router-dom";

const tokensResp = { user: USER, tokens: { access_token: "a1", refresh_token: "r1", token_type: "bearer" } };

describe("login form", () => {
  it("validates before calling the API", async () => {
    const api = mockApi({});
    renderApp(<LoginPage />);
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByText("Enter your email")).toBeInTheDocument();
    expect(screen.getByText("Enter your password")).toBeInTheDocument();
    expect(api.calls).toHaveLength(0);
  });

  it("shows the server's message for bad credentials", async () => {
    mockApi({ "POST /api/v1/auth/login": { status: 401, json: { error: { code: "invalid_credentials", message: "Incorrect email or password" } } } });
    renderApp(<LoginPage />);
    await userEvent.type(screen.getByLabelText("Email"), "asha@example.com");
    await userEvent.type(screen.getByLabelText("Password"), "wrong-pass1");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Incorrect email or password");
    expect(localStorage.getItem("resolveai.access")).toBeNull();
  });

  it("stores the session and leaves the login page on success", async () => {
    mockApi({ "POST /api/v1/auth/login": { json: tokensResp }, "GET /api/v1/auth/me": USER });
    renderApp(<LoginPage />, { url: "/login", path: "/login" });
    await userEvent.type(screen.getByLabelText("Email"), "asha@example.com");
    await userEvent.type(screen.getByLabelText("Password"), "Passw0rd!x");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await waitFor(() => expect(screen.getByTestId("elsewhere")).toBeInTheDocument());
    expect(localStorage.getItem("resolveai.access")).toBe("a1");
  });
});

describe("two-step verification at sign-in", () => {
  async function fillLogin() {
    await userEvent.type(screen.getByLabelText("Email"), "asha@example.com");
    await userEvent.type(screen.getByLabelText("Password"), "Passw0rd!x");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
  }
  const mfaStep = { mfa_required: true, mfa_token: "m1", user: null, tokens: null };

  it("asks for a code, stores no session until it is verified, then signs in", async () => {
    const api = mockApi({ "POST /api/v1/auth/login": { json: mfaStep }, "POST /api/v1/auth/mfa/verify": { json: tokensResp }, "GET /api/v1/auth/me": USER });
    renderApp(<LoginPage />, { url: "/login", path: "/login" });
    await fillLogin();
    expect(await screen.findByText("Two-step verification")).toBeInTheDocument();
    expect(localStorage.getItem("resolveai.access")).toBeNull();
    const verify = screen.getByRole("button", { name: "Verify and sign in" });
    expect(verify).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Code"), "123456");
    await userEvent.click(verify);
    await waitFor(() => expect(screen.getByTestId("elsewhere")).toBeInTheDocument());
    expect(api.calls.find((c) => c.key === "POST /api/v1/auth/mfa/verify")?.body).toEqual({ mfa_token: "m1", code: "123456" });
    expect(localStorage.getItem("resolveai.access")).toBe("a1");
  });

  it("shows a wrong-code error and lets the user retry", async () => {
    mockApi({ "POST /api/v1/auth/login": { json: mfaStep }, "POST /api/v1/auth/mfa/verify": { status: 401, json: { error: { code: "unauthorized", message: "That code is not correct." } } } });
    renderApp(<LoginPage />, { url: "/login", path: "/login" });
    await fillLogin();
    await userEvent.type(await screen.findByLabelText("Code"), "000000");
    await userEvent.click(screen.getByRole("button", { name: "Verify and sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("That code is not correct.");
    expect(screen.getByLabelText("Code")).toBeInTheDocument();
  });

  it("returns to the password step when the sign-in expired", async () => {
    mockApi({ "POST /api/v1/auth/login": { json: mfaStep }, "POST /api/v1/auth/mfa/verify": { status: 401, json: { error: { code: "unauthorized", message: "Your sign-in expired. Start again." } } } });
    renderApp(<LoginPage />, { url: "/login", path: "/login" });
    await fillLogin();
    await userEvent.type(await screen.findByLabelText("Code"), "123456");
    await userEvent.click(screen.getByRole("button", { name: "Verify and sign in" }));
    expect(await screen.findByRole("button", { name: "Sign in" })).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("expired");
  });
});

describe("register form", () => {
  it("enforces the password rules and confirmation", async () => {
    const api = mockApi({});
    renderApp(<RegisterPage />);
    await userEvent.type(screen.getByLabelText("Full name"), "Asha Rao");
    await userEvent.type(screen.getByLabelText("Email"), "asha@example.com");
    await userEvent.type(screen.getByLabelText("Password"), "short");
    await userEvent.type(screen.getByLabelText("Confirm password"), "different");
    await userEvent.click(screen.getByRole("button", { name: "Create account" }));
    expect(await screen.findByText("Use at least 8 characters")).toBeInTheDocument();
    expect(screen.getByText("Passwords do not match")).toBeInTheDocument();
    expect(api.calls).toHaveLength(0);
  });

  it("surfaces a server-side field error such as a duplicate email", async () => {
    mockApi({ "POST /api/v1/auth/register": { status: 409, json: { error: { code: "conflict", message: "An account with this email already exists" } } } });
    renderApp(<RegisterPage />);
    await userEvent.type(screen.getByLabelText("Full name"), "Asha Rao");
    await userEvent.type(screen.getByLabelText("Email"), "asha@example.com");
    await userEvent.type(screen.getByLabelText("Password"), "Passw0rd!x");
    await userEvent.type(screen.getByLabelText("Confirm password"), "Passw0rd!x");
    await userEvent.click(screen.getByRole("button", { name: "Create account" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("already exists");
  });

  it("matches the server's password policy", () => {
    expect(passwordSchema.safeParse("Passw0rd!x").success).toBe(true);
    expect(passwordSchema.safeParse("allletters").success).toBe(false);
    expect(passwordSchema.safeParse("12345678").success).toBe(false);
  });
});

describe("forgot password", () => {
  const MSG = "If that address has an account, a reset link has been sent.";

  it("asks the server and shows its generic answer", async () => {
    const api = mockApi({ "POST /api/v1/auth/forgot-password": { json: { message: MSG } }, "GET /health": { json: { status: "ok", mock_mode: false, environment: "production" } } });
    renderApp(<ForgotPasswordPage />);
    await userEvent.type(screen.getByLabelText("Email"), "asha@example.com");
    await userEvent.click(screen.getByRole("button", { name: "Email me a reset link" }));
    expect(await screen.findByText(/a reset link has been sent/i)).toBeInTheDocument();
    expect(api.calls.find((c) => c.key === "POST /api/v1/auth/forgot-password")?.body).toEqual({ email: "asha@example.com" });
    expect(screen.queryByText(/no email is actually sent/i)).not.toBeInTheDocument();
  });

  it("says plainly when this is a demo deployment that sends no email", async () => {
    mockApi({ "POST /api/v1/auth/forgot-password": { json: { message: MSG } }, "GET /health": { json: { status: "ok", mock_mode: true, environment: "development" } } });
    renderApp(<ForgotPasswordPage />);
    await userEvent.type(screen.getByLabelText("Email"), "asha@example.com");
    await userEvent.click(screen.getByRole("button", { name: "Email me a reset link" }));
    expect(await screen.findByText(/no email is actually sent/i)).toBeInTheDocument();
  });

  it("validates the address before calling the API", async () => {
    const api = mockApi({});
    renderApp(<ForgotPasswordPage />);
    await userEvent.click(screen.getByRole("button", { name: "Email me a reset link" }));
    expect(await screen.findByText("Enter your email")).toBeInTheDocument();
    expect(api.calls.filter((c) => c.key.startsWith("POST"))).toHaveLength(0);
  });
});

describe("reset password", () => {
  const TOKEN = "t".repeat(43);

  it("reads the token from the URL fragment, posts it, and removes it from the address bar", async () => {
    const api = mockApi({ "POST /api/v1/auth/reset-password": { status: 204 } });
    renderApp(<ResetPasswordPage />, { url: `/reset-password#token=${TOKEN}`, path: "/reset-password" });
    await userEvent.type(screen.getByLabelText("New password"), "BrandNew123");
    await userEvent.type(screen.getByLabelText("Confirm new password"), "BrandNew123");
    await userEvent.click(screen.getByRole("button", { name: "Change password" }));
    await waitFor(() => expect(screen.getByTestId("elsewhere")).toBeInTheDocument());
    expect(api.calls.find((c) => c.key === "POST /api/v1/auth/reset-password")?.body).toEqual({ token: TOKEN, new_password: "BrandNew123" });
  });

  it("shows the server's message for an expired link", async () => {
    mockApi({ "POST /api/v1/auth/reset-password": { status: 422, json: { error: { code: "validation_error", message: "This link is invalid or has expired. Request a new one." } } } });
    renderApp(<ResetPasswordPage />, { url: `/reset-password#token=${TOKEN}`, path: "/reset-password" });
    await userEvent.type(screen.getByLabelText("New password"), "BrandNew123");
    await userEvent.type(screen.getByLabelText("Confirm new password"), "BrandNew123");
    await userEvent.click(screen.getByRole("button", { name: "Change password" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("invalid or has expired");
  });

  it("does not show the form when the link has no token", () => {
    mockApi({});
    renderApp(<ResetPasswordPage />, { url: "/reset-password", path: "/reset-password" });
    expect(screen.getByText("This link is incomplete")).toBeInTheDocument();
    expect(screen.queryByLabelText("New password")).not.toBeInTheDocument();
  });

  it("enforces the password rules locally", async () => {
    const api = mockApi({});
    renderApp(<ResetPasswordPage />, { url: `/reset-password#token=${TOKEN}`, path: "/reset-password" });
    await userEvent.type(screen.getByLabelText("New password"), "short");
    await userEvent.type(screen.getByLabelText("Confirm new password"), "other");
    await userEvent.click(screen.getByRole("button", { name: "Change password" }));
    expect(await screen.findByText("Use at least 8 characters")).toBeInTheDocument();
    expect(api.calls.filter((c) => c.key.startsWith("POST"))).toHaveLength(0);
  });
});

describe("verify email", () => {
  const TOKEN = "v".repeat(43);

  it("confirms once on load", async () => {
    const api = mockApi({ "POST /api/v1/auth/verify-email": { status: 204 } });
    renderApp(<VerifyEmailPage />, { url: `/verify-email#token=${TOKEN}`, path: "/verify-email" });
    expect(await screen.findByText("Email confirmed")).toBeInTheDocument();
    expect(api.calls.filter((c) => c.key === "POST /api/v1/auth/verify-email")).toHaveLength(1);
  });

  it("reports an invalid link without claiming success", async () => {
    mockApi({ "POST /api/v1/auth/verify-email": { status: 422, json: { error: { code: "validation_error", message: "This link is invalid or has expired. Request a new one." } } } });
    renderApp(<VerifyEmailPage />, { url: `/verify-email#token=${TOKEN}`, path: "/verify-email" });
    expect(await screen.findByText("Could not confirm this address")).toBeInTheDocument();
    expect(screen.queryByText("Email confirmed")).not.toBeInTheDocument();
  });

  it("does not call the API without a token", () => {
    const api = mockApi({});
    renderApp(<VerifyEmailPage />, { url: "/verify-email", path: "/verify-email" });
    expect(screen.getByText("Could not confirm this address")).toBeInTheDocument();
    expect(api.calls).toHaveLength(0);
  });
});

describe("protected routes", () => {
  const tree = (
    <Routes>
      <Route element={<ProtectedRoute />}><Route path="/dashboard" element={<p>secret dashboard</p>} /></Route>
      <Route path="/login" element={<p>login page</p>} />
    </Routes>
  );

  it("redirects anonymous visitors to sign in", async () => {
    mockApi({});
    renderApp(tree, { url: "/dashboard" });
    expect(await screen.findByText("login page")).toBeInTheDocument();
    expect(screen.queryByText("secret dashboard")).not.toBeInTheDocument();
  });

  it("lets a signed-in user through", async () => {
    mockApi({ "GET /api/v1/auth/me": USER });
    signIn();
    renderApp(tree, { url: "/dashboard" });
    expect(await screen.findByText("secret dashboard")).toBeInTheDocument();
  });

  it("drops an invalid stored session", async () => {
    mockApi({ "GET /api/v1/auth/me": { status: 401, json: { error: { code: "unauthorized", message: "expired" } } }, "POST /api/v1/auth/refresh": { status: 401, json: { error: { code: "unauthorized", message: "bad" } } } });
    signIn();
    renderApp(tree, { url: "/dashboard" });
    expect(await screen.findByText("login page")).toBeInTheDocument();
    expect(localStorage.getItem("resolveai.access")).toBeNull();
  });
});
