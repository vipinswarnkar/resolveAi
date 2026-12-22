import { zodResolver } from "@hookform/resolvers/zod";
import { useEffect, useRef, useState } from "react";
import { useForm } from "react-hook-form";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { z } from "zod";
import { ApiError } from "@/api/client";
import { authLinks, useHealth } from "@/api/hooks";
import { useAuth } from "@/auth/AuthContext";
import { AuthLayout } from "@/components/layout/AuthLayout";
import { Button } from "@/components/ui/button";
import { Alert } from "@/components/ui/feedback";
import { Field, Input } from "@/components/ui/form";

/* Mirrors the server rule (>= 8 characters, a letter and a digit); the server remains the authority. */
export const passwordSchema = z
  .string()
  .min(8, "Use at least 8 characters")
  .regex(/[A-Za-z]/, "Include at least one letter")
  .regex(/\d/, "Include at least one number");

const loginSchema = z.object({
  email: z.string().min(1, "Enter your email").email("Enter a valid email address"),
  password: z.string().min(1, "Enter your password"),
});
type LoginValues = z.infer<typeof loginSchema>;

export function LoginPage() {
  const { login, completeMfa } = useAuth();
  const nav = useNavigate();
  const loc = useLocation();
  const [error, setError] = useState<string | null>(null);
  const [mfaToken, setMfaToken] = useState<string | null>(null);
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const goHome = () => nav((loc.state as { from?: string } | null)?.from ?? "/dashboard", { replace: true });
  const notice = (loc.state as { notice?: string } | null)?.notice;
  const { register, handleSubmit, formState: { errors, isSubmitting } } = useForm<LoginValues>({ resolver: zodResolver(loginSchema) });

  const onSubmit = handleSubmit(async (v) => {
    setError(null);
    try {
      const r = await login(v.email, v.password);
      if (r.mfaToken) { setMfaToken(r.mfaToken); return; }
      goHome();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not reach the server. Check your connection and try again.");
    }
  });

  async function submitCode(e: React.FormEvent) {
    e.preventDefault();
    if (!mfaToken) return;
    setError(null);
    setBusy(true);
    try {
      await completeMfa(mfaToken, code.trim());
      goHome();
    } catch (err) {
      const expired = err instanceof ApiError && err.status === 401 && /expired/i.test(err.message);
      if (expired) { setMfaToken(null); setCode(""); }
      setError(err instanceof ApiError ? err.message : "Could not reach the server. Check your connection and try again.");
    } finally { setBusy(false); }
  }

  if (mfaToken) {
    return (
      <AuthLayout title="Two-step verification" subtitle="Enter the 6-digit code from your authenticator app."
        footer={<button type="button" className="font-medium text-accent-600 hover:underline" onClick={() => { setMfaToken(null); setCode(""); setError(null); }}>Back to sign in</button>}>
        <form onSubmit={submitCode} noValidate className="space-y-4">
          {error && <Alert tone="error">{error}</Alert>}
          <Field label="Code" htmlFor="mfa-code" hint="Lost your phone? Enter one of your recovery codes instead.">
            <Input id="mfa-code" inputMode="text" autoComplete="one-time-code" autoFocus value={code} onChange={(e) => setCode(e.target.value)} />
          </Field>
          <Button type="submit" className="w-full" loading={busy} disabled={code.trim().length < 6}>Verify and sign in</Button>
        </form>
      </AuthLayout>
    );
  }

  return (
    <AuthLayout
      title="Sign in"
      subtitle="Continue to your complaints."
      footer={<>New to ResolveAI? <Link className="font-medium text-accent-600 hover:underline" to="/register">Create an account</Link></>}
    >
      <form onSubmit={onSubmit} noValidate className="space-y-4">
        {notice && <Alert tone="success">{notice}</Alert>}
        {error && <Alert tone="error">{error}</Alert>}
        <Field label="Email" htmlFor="email" error={errors.email?.message}>
          <Input id="email" type="email" autoComplete="email" aria-invalid={!!errors.email} {...register("email")} />
        </Field>
        <Field label="Password" htmlFor="password" error={errors.password?.message}>
          <Input id="password" type="password" autoComplete="current-password" aria-invalid={!!errors.password} {...register("password")} />
        </Field>
        <div className="flex justify-end"><Link to="/forgot-password" className="text-xs font-medium text-accent-600 hover:underline">Forgot password?</Link></div>
        <Button type="submit" className="w-full" loading={isSubmitting}>Sign in</Button>
      </form>
    </AuthLayout>
  );
}

const registerSchema = z.object({
  name: z.string().trim().min(2, "Enter your full name"),
  email: z.string().min(1, "Enter your email").email("Enter a valid email address"),
  password: passwordSchema,
  confirm: z.string(),
}).refine((v) => v.password === v.confirm, { path: ["confirm"], message: "Passwords do not match" });
type RegisterValues = z.infer<typeof registerSchema>;

export function RegisterPage() {
  const { register: signUp } = useAuth();
  const nav = useNavigate();
  const [error, setError] = useState<string | null>(null);
  const { register, handleSubmit, setError: setFieldError, formState: { errors, isSubmitting } } =
    useForm<RegisterValues>({ resolver: zodResolver(registerSchema) });

  const onSubmit = handleSubmit(async (v) => {
    setError(null);
    try {
      await signUp(v.name, v.email, v.password);
      nav("/dashboard", { replace: true });
    } catch (e) {
      if (e instanceof ApiError) {
        const fields = e.fieldErrors;
        if (fields.email) setFieldError("email", { message: fields.email });
        if (fields.password) setFieldError("password", { message: fields.password });
        if (!Object.keys(fields).length) setError(e.message);
      } else setError("Could not reach the server. Check your connection and try again.");
    }
  });

  return (
    <AuthLayout
      title="Create your account"
      subtitle="Free to use. Your complaints and documents stay private to you."
      footer={<>Already registered? <Link className="font-medium text-accent-600 hover:underline" to="/login">Sign in</Link></>}
    >
      <form onSubmit={onSubmit} noValidate className="space-y-4">
        {error && <Alert tone="error">{error}</Alert>}
        <Field label="Full name" htmlFor="name" error={errors.name?.message}>
          <Input id="name" autoComplete="name" aria-invalid={!!errors.name} {...register("name")} />
        </Field>
        <Field label="Email" htmlFor="email" error={errors.email?.message}>
          <Input id="email" type="email" autoComplete="email" aria-invalid={!!errors.email} {...register("email")} />
        </Field>
        <Field label="Password" htmlFor="password" hint="At least 8 characters, with a letter and a number." error={errors.password?.message}>
          <Input id="password" type="password" autoComplete="new-password" aria-invalid={!!errors.password} {...register("password")} />
        </Field>
        <Field label="Confirm password" htmlFor="confirm" error={errors.confirm?.message}>
          <Input id="confirm" type="password" autoComplete="new-password" aria-invalid={!!errors.confirm} {...register("confirm")} />
        </Field>
        <Button type="submit" className="w-full" loading={isSubmitting}>Create account</Button>
      </form>
    </AuthLayout>
  );
}

const forgotSchema = z.object({ email: z.string().min(1, "Enter your email").email("Enter a valid email address") });

export function ForgotPasswordPage() {
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const health = useHealth();
  const { register, handleSubmit, formState: { errors, isSubmitting } } = useForm<z.infer<typeof forgotSchema>>({ resolver: zodResolver(forgotSchema) });
  const onSubmit = handleSubmit(async (v) => {
    setError(null);
    try {
      setMessage((await authLinks.forgot(v.email)).message);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not reach the server. Check your connection and try again.");
    }
  });
  return (
    <AuthLayout
      title="Reset your password"
      subtitle="Enter the email you registered with."
      footer={<Link className="font-medium text-accent-600 hover:underline" to="/login">Back to sign in</Link>}
    >
      {message ? (
        <div className="space-y-3">
          <Alert tone="success" title="Check your inbox">{message} The link works once and expires in 30 minutes.</Alert>
          {health.data?.mock_mode && <Alert tone="warn">This is a demo deployment: no email is actually sent.</Alert>}
        </div>
      ) : (
        <form onSubmit={onSubmit} noValidate className="space-y-4">
          {error && <Alert tone="error">{error}</Alert>}
          <Field label="Email" htmlFor="email" error={errors.email?.message}>
            <Input id="email" type="email" autoComplete="email" aria-invalid={!!errors.email} {...register("email")} />
          </Field>
          <Button type="submit" className="w-full" loading={isSubmitting}>Email me a reset link</Button>
        </form>
      )}
    </AuthLayout>
  );
}

/** The token travels in the URL #fragment (never sent to a server or Referer) and is removed from the address bar. */
function useFragmentToken(): string | null {
  const { hash } = useLocation();
  // Read once on first render: the fragment is stripped below, so later renders must not depend on it.
  const [token] = useState(() => new URLSearchParams(hash.replace(/^#/, "")).get("token"));
  useEffect(() => {
    if (token) window.history.replaceState(null, "", window.location.pathname + window.location.search);
  }, [token]);
  return token;
}

const resetSchema = z.object({ password: passwordSchema, confirm: z.string() })
  .refine((v) => v.password === v.confirm, { path: ["confirm"], message: "Passwords do not match" });

export function ResetPasswordPage() {
  const token = useFragmentToken();
  const nav = useNavigate();
  const [error, setError] = useState<string | null>(null);
  const { register, handleSubmit, formState: { errors, isSubmitting } } = useForm<z.infer<typeof resetSchema>>({ resolver: zodResolver(resetSchema) });
  const onSubmit = handleSubmit(async (v) => {
    setError(null);
    try {
      await authLinks.reset(token ?? "", v.password);
      nav("/login", { replace: true, state: { notice: "Password changed. Sign in with your new password." } });
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not reach the server. Check your connection and try again.");
    }
  });
  return (
    <AuthLayout title="Choose a new password" subtitle="Use at least 8 characters, with a letter and a number."
      footer={<Link className="font-medium text-accent-600 hover:underline" to="/forgot-password">Request a new link</Link>}>
      {!token ? (
        <Alert tone="error" title="This link is incomplete">Open the link from your email again, or request a new one.</Alert>
      ) : (
        <form onSubmit={onSubmit} noValidate className="space-y-4">
          {error && <Alert tone="error">{error}</Alert>}
          <Field label="New password" htmlFor="password" error={errors.password?.message}>
            <Input id="password" type="password" autoComplete="new-password" aria-invalid={!!errors.password} {...register("password")} />
          </Field>
          <Field label="Confirm new password" htmlFor="confirm" error={errors.confirm?.message}>
            <Input id="confirm" type="password" autoComplete="new-password" aria-invalid={!!errors.confirm} {...register("confirm")} />
          </Field>
          <Button type="submit" className="w-full" loading={isSubmitting}>Change password</Button>
        </form>
      )}
    </AuthLayout>
  );
}

export function VerifyEmailPage() {
  const token = useFragmentToken();
  const [state, setState] = useState<"working" | "ok" | "error">(token ? "working" : "error");
  const [message, setMessage] = useState<string | null>(token ? null : "This link is incomplete. Open the link from your email again.");
  const started = useRef(false);
  useEffect(() => {
    if (!token || started.current) return;
    started.current = true;
    authLinks.verify(token)
      .then(() => setState("ok"))
      .catch((e) => { setState("error"); setMessage(e instanceof ApiError ? e.message : "Could not reach the server. Try again."); });
  }, [token]);
  return (
    <AuthLayout title="Confirm your email" subtitle="" footer={<Link className="font-medium text-accent-600 hover:underline" to="/dashboard">Go to ResolveAI</Link>}>
      {state === "working" && <p role="status" className="text-sm text-ink-600">Confirming your address…</p>}
      {state === "ok" && <Alert tone="success" title="Email confirmed">You will now receive updates you have turned on in Settings.</Alert>}
      {state === "error" && <Alert tone="error" title="Could not confirm this address">{message} You can request a new link from Settings after signing in.</Alert>}
    </AuthLayout>
  );
}
