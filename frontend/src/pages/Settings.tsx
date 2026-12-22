import { zodResolver } from "@hookform/resolvers/zod";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { useNavigate } from "react-router-dom";
import { z } from "zod";
import { ApiError } from "@/api/client";
import { download } from "@/api/client";
import { TwoStepCard } from "@/components/domain/TwoStepCard";
import { useAccountActions, useHealth, useSecurityActivity } from "@/api/hooks";
import { useAuth } from "@/auth/AuthContext";
import { PageHeader } from "@/components/layout/PageHeader";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogClose, DialogContent } from "@/components/ui/dialog";
import { Alert } from "@/components/ui/feedback";
import { Field, Input } from "@/components/ui/form";
import { passwordSchema } from "./AuthPages";

const profileSchema = z.object({ name: z.string().trim().min(2, "Enter your name"), phone: z.string().trim().max(30).optional() });
const pwSchema = z.object({ current_password: z.string().min(1, "Enter your current password"), new_password: passwordSchema, confirm: z.string() })
  .refine((v) => v.new_password === v.confirm, { path: ["confirm"], message: "Passwords do not match" });

const EVENT_LABELS: Record<string, string> = {
  register: "Account created", login: "Sign-in", login_blocked: "Sign-in blocked (too many failures)", logout_all: "Signed out of all devices",
  mfa_enabled: "Two-step verification turned on", mfa_disabled: "Two-step verification turned off", mfa_recovery_code_used: "Recovery code used", refresh_reuse_detected: "Session ended: a sign-in token was reused", password_changed: "Password changed", password_change: "Password change attempt", password_reset_requested: "Password reset requested",
  password_reset: "Password reset", email_verified: "Email confirmed", data_exported: "Data exported",
  evidence_uploaded: "File uploaded", evidence_deleted: "File deleted", evidence_rejected: "File rejected", draft_approved: "Draft approved",
};

export function SettingsPage() {
  const { user, logout } = useAuth();
  const nav = useNavigate();
  const acct = useAccountActions();
  const health = useHealth();
  const activity = useSecurityActivity();
  const [saved, setSaved] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [delOpen, setDelOpen] = useState(false);
  const [delPw, setDelPw] = useState("");
  const [delErr, setDelErr] = useState<string | null>(null);

  const profile = useForm<z.infer<typeof profileSchema>>({ resolver: zodResolver(profileSchema), values: { name: user?.name ?? "", phone: user?.phone ?? "" } });
  const pw = useForm<z.infer<typeof pwSchema>>({ resolver: zodResolver(pwSchema) });
  const prefs = user?.notification_prefs ?? { email_updates: true, follow_up_reminders: true };

  const flash = (m: string) => { setSaved(m); setTimeout(() => setSaved(null), 4000); };
  const fail = (e: unknown) => setErr(e instanceof ApiError ? e.message : "Something went wrong.");

  return (
    <>
      <PageHeader title="Settings" description="Your profile, notifications and account." />
      {saved && <Alert tone="success" className="mb-4">{saved}</Alert>}
      {err && <Alert tone="error" className="mb-4">{err}</Alert>}
      <div className="grid max-w-3xl gap-6">
        <Card>
          <CardHeader><div><CardTitle>Profile</CardTitle><CardDescription>{user?.email}</CardDescription></div></CardHeader>
          <CardContent>
            <form className="space-y-4" noValidate onSubmit={profile.handleSubmit(async (v) => { setErr(null); try { await acct.updateProfile.mutateAsync({ name: v.name, phone: v.phone || null }); flash("Profile saved."); } catch (e) { fail(e); } })}>
              <div className="grid gap-4 sm:grid-cols-2">
                <Field label="Name" htmlFor="s-name" error={profile.formState.errors.name?.message}><Input id="s-name" {...profile.register("name")} /></Field>
                <Field label="Phone" htmlFor="s-phone"><Input id="s-phone" type="tel" {...profile.register("phone")} /></Field>
              </div>
              <Button type="submit" loading={acct.updateProfile.isPending}>Save profile</Button>
            </form>
            <div className="mt-4 border-t border-line pt-4 text-sm" data-testid="email-verification">
              {user?.email_verified ? (
                <p className="text-ink-700">Your email address is confirmed.</p>
              ) : (
                <div className="space-y-2">
                  <Alert tone="warn">Your email address is not confirmed, so update and reminder emails are not sent to it.</Alert>
                  {health.data?.mock_mode && <p className="text-xs text-ink-500">This is a demo deployment: no email is actually sent.</p>}
                  <Button variant="outline" size="sm" loading={acct.requestVerification.isPending}
                    onClick={() => { setErr(null); acct.requestVerification.mutate(undefined, { onSuccess: (r) => flash(r.message), onError: fail }); }}>
                    Send confirmation email
                  </Button>
                </div>
              )}
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader><div><CardTitle>Notifications</CardTitle><CardDescription>Updates and reminders are emailed only to a confirmed address. Password and verification emails are always sent.</CardDescription></div></CardHeader>
          <CardContent className="space-y-3">
            {([["email_updates", "Email me about complaint updates"], ["follow_up_reminders", "Email me when a follow-up is due"]] as const).map(([k, label]) => (
              <label key={k} className="flex items-center gap-3 text-sm">
                <input type="checkbox" className="size-4 accent-[#2f58b8]" checked={prefs[k] ?? true}
                  onChange={(e) => acct.updateProfile.mutate({ notification_prefs: { ...prefs, email_updates: prefs.email_updates ?? true, follow_up_reminders: prefs.follow_up_reminders ?? true, [k]: e.target.checked } })} />
                {label}
              </label>
            ))}
          </CardContent>
        </Card>

        <TwoStepCard />

        <Card>
          <CardHeader><div><CardTitle>Security and your data</CardTitle><CardDescription>Recent sign-in activity, session control and a copy of your data.</CardDescription></div></CardHeader>
          <CardContent className="space-y-4">
            <div>
              <h3 className="text-sm font-medium text-ink-800">Recent activity</h3>
              {activity.isLoading ? <p className="mt-1 text-sm text-ink-500">Loading…</p> : (activity.data ?? []).length === 0 ? (
                <p className="mt-1 text-sm text-ink-500">No activity recorded yet.</p>
              ) : (
                <ul className="mt-2 divide-y divide-line text-sm" data-testid="security-activity">
                  {(activity.data ?? []).slice(0, 8).map((e, i) => (
                    <li key={`${e.created_at}-${i}`} className="flex justify-between gap-3 py-1.5">
                      <span>{EVENT_LABELS[e.event] ?? e.event.replace(/_/g, " ")}{e.outcome !== "ok" && <span className="ml-2 text-xs text-bad-600">{e.outcome === "denied" ? "failed" : e.outcome}</span>}</span>
                      <time className="text-ink-500" dateTime={e.created_at}>{new Date(e.created_at).toLocaleString()}</time>
                    </li>
                  ))}
                </ul>
              )}
            </div>
            <div className="flex flex-wrap gap-3">
              <Button variant="outline" loading={acct.logoutAll.isPending}
                onClick={async () => { setErr(null); try { await acct.logoutAll.mutateAsync(); logout(); nav("/login", { replace: true, state: { notice: "Signed out of all devices." } }); } catch (e) { fail(e); } }}>
                Sign out everywhere
              </Button>
              <Button variant="outline" onClick={async () => { setErr(null); try { await download("/auth/me/export", "resolveai-export.json"); flash("Your data export has been downloaded."); } catch (e) { fail(e); } }}>
                Download my data
              </Button>
            </div>
            <p className="text-xs text-ink-500">The export lists your profile, complaints, evidence text, drafts and investigations as JSON. Original files can be downloaded from the Evidence Vault.</p>
          </CardContent>
        </Card>

        <Card>
          <CardHeader><div><CardTitle>Change password</CardTitle><CardDescription>Changing your password signs you out on every device.</CardDescription></div></CardHeader>
          <CardContent>
            <form className="max-w-sm space-y-4" noValidate onSubmit={pw.handleSubmit(async (v) => { setErr(null); try { await acct.changePassword.mutateAsync({ current_password: v.current_password, new_password: v.new_password }); pw.reset(); logout(); nav("/login", { replace: true, state: { notice: "Password changed. Sign in again with your new password." } }); } catch (e) { fail(e); } })}>
              <Field label="Current password" htmlFor="p-cur" error={pw.formState.errors.current_password?.message}><Input id="p-cur" type="password" autoComplete="current-password" {...pw.register("current_password")} /></Field>
              <Field label="New password" htmlFor="p-new" error={pw.formState.errors.new_password?.message}><Input id="p-new" type="password" autoComplete="new-password" {...pw.register("new_password")} /></Field>
              <Field label="Confirm new password" htmlFor="p-conf" error={pw.formState.errors.confirm?.message}><Input id="p-conf" type="password" autoComplete="new-password" {...pw.register("confirm")} /></Field>
              <Button type="submit" loading={acct.changePassword.isPending}>Change password</Button>
            </form>
          </CardContent>
        </Card>

        <Card>
          <CardHeader><div><CardTitle>About this deployment</CardTitle></div></CardHeader>
          <CardContent className="text-sm text-ink-700">
            {health.data ? <p>Environment: <strong>{health.data.environment}</strong>. Providers: <strong>{health.data.mock_mode ? "simulated (mock mode)" : "real"}</strong>.</p> : <p>Status unavailable.</p>}
          </CardContent>
        </Card>

        <Card className="border-[#f0bdb9]">
          <CardHeader><div><CardTitle>Delete account</CardTitle><CardDescription>Permanently removes your account, complaints, files and drafts.</CardDescription></div></CardHeader>
          <CardContent><Button variant="danger" onClick={() => setDelOpen(true)}>Delete my account</Button></CardContent>
        </Card>
      </div>

      <Dialog open={delOpen} onOpenChange={setDelOpen}>
        <DialogContent title="Delete your account?" description="This cannot be undone. Enter your password to confirm.">
          <div className="space-y-4">
            {delErr && <Alert tone="error">{delErr}</Alert>}
            <Field label="Password" htmlFor="del-pw"><Input id="del-pw" type="password" autoComplete="current-password" value={delPw} onChange={(e) => setDelPw(e.target.value)} /></Field>
            <div className="flex justify-end gap-2">
              <DialogClose asChild><Button variant="ghost">Cancel</Button></DialogClose>
              <Button variant="danger" disabled={!delPw} loading={acct.deleteAccount.isPending}
                onClick={async () => { setDelErr(null); try { await acct.deleteAccount.mutateAsync(delPw); logout(); nav("/"); } catch (e) { setDelErr(e instanceof ApiError ? e.message : "Could not delete the account."); } }}>Delete permanently</Button>
            </div>
          </div>
        </DialogContent>
      </Dialog>
    </>
  );
}
