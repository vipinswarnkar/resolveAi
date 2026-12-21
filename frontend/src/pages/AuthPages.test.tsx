import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { ForgotPasswordPage, LoginPage, RegisterPage, passwordSchema } from "./AuthPages";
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
  it("is honest that no reset email is sent", async () => {
    const api = mockApi({});
    renderApp(<ForgotPasswordPage />);
    await userEvent.type(screen.getByLabelText("Email"), "asha@example.com");
    await userEvent.click(screen.getByRole("button", { name: "Request reset" }));
    expect(await screen.findByText("Password reset is not available yet")).toBeInTheDocument();
    expect(screen.getByText(/no message has been sent/i)).toBeInTheDocument();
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
