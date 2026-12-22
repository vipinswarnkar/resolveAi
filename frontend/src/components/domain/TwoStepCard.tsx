import { Copy, Download, ShieldCheck } from "lucide-react";
import QRCode from "qrcode";
import { useEffect, useState } from "react";
import { ApiError } from "@/api/client";
import { useMfa } from "@/api/hooks";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Alert } from "@/components/ui/feedback";
import { Field, Input } from "@/components/ui/form";

type Step = "idle" | "password" | "scan" | "codes" | "disable" | "regenerate";

function Qr({ uri }: { uri: string }) {
  const [src, setSrc] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    QRCode.toDataURL(uri, { margin: 1, width: 192 }).then((d) => { if (live) setSrc(d); }, () => { if (live) setSrc(null); });
    return () => { live = false; };
  }, [uri]);
  return src ? <img src={src} alt="QR code to add ResolveAI to your authenticator app" width={192} height={192} className="rounded border border-line bg-white" /> : null;
}

function RecoveryCodes({ codes, onDone }: { codes: string[]; onDone: () => void }) {
  const text = codes.join("\n");
  const [copied, setCopied] = useState(false);
  return (
    <div className="space-y-3">
      <Alert tone="warn" title="Save your recovery codes now">
        Each code works once if you lose your phone. They are shown only this one time and cannot be recovered later.
      </Alert>
      <ul className="grid grid-cols-2 gap-1 rounded-md border border-line bg-surface-50 p-3 font-mono text-sm" aria-label="Recovery codes">
        {codes.map((c) => <li key={c}>{c}</li>)}
      </ul>
      <div className="flex flex-wrap gap-2">
        <Button type="button" variant="outline" size="sm" onClick={async () => { try { await navigator.clipboard.writeText(text); setCopied(true); } catch { /* clipboard blocked */ } }}>
          <Copy />{copied ? "Copied" : "Copy"}
        </Button>
        <Button type="button" variant="outline" size="sm" onClick={() => {
          const url = URL.createObjectURL(new Blob([`ResolveAI recovery codes\n\n${text}\n`], { type: "text/plain" }));
          const a = document.createElement("a"); a.href = url; a.download = "resolveai-recovery-codes.txt"; a.click(); URL.revokeObjectURL(url);
        }}><Download />Download</Button>
        <Button type="button" size="sm" onClick={onDone}>I have saved them</Button>
      </div>
    </div>
  );
}

export function TwoStepCard() {
  const mfa = useMfa();
  const [step, setStep] = useState<Step>("idle");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [setup, setSetup] = useState<{ secret: string; otpauth_uri: string } | null>(null);
  const [codes, setCodes] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const enabled = mfa.status.data?.enabled ?? false;
  const left = mfa.status.data?.recovery_codes_left ?? 0;

  const reset = () => { setStep("idle"); setPassword(""); setCode(""); setSetup(null); setError(null); };
  const fail = (e: unknown) => setError(e instanceof ApiError ? e.message : "Something went wrong. Try again.");

  async function run(fn: () => Promise<void>) { setError(null); try { await fn(); } catch (e) { fail(e); } }

  return (
    <Card>
      <CardHeader>
        <div>
          <CardTitle>Two-step verification</CardTitle>
          <CardDescription>Ask for a code from an authenticator app (Google Authenticator, Authy, 1Password…) as well as your password when you sign in.</CardDescription>
        </div>
        {enabled && <span className="inline-flex items-center gap-1 text-sm font-medium text-ok-600"><ShieldCheck className="size-4" aria-hidden />On</span>}
      </CardHeader>
      <CardContent className="space-y-4">
        {mfa.status.isError && <Alert tone="error">Could not load your two-step verification status.</Alert>}
        {error && <Alert tone="error">{error}</Alert>}

        {step === "idle" && !enabled && (
          <Button variant="outline" onClick={() => setStep("password")} disabled={mfa.status.isPending}>Set up two-step verification</Button>
        )}
        {step === "idle" && enabled && (
          <div className="space-y-2">
            <p className="text-sm text-ink-700">{left} recovery code{left === 1 ? "" : "s"} left.{left <= 2 && " Consider generating new ones."}</p>
            <div className="flex flex-wrap gap-2">
              <Button variant="outline" onClick={() => setStep("regenerate")}>New recovery codes</Button>
              <Button variant="outline" onClick={() => setStep("disable")}>Turn off</Button>
            </div>
          </div>
        )}

        {step === "password" && (
          <form className="max-w-sm space-y-3" noValidate onSubmit={(e) => { e.preventDefault(); void run(async () => { setSetup(await mfa.setup.mutateAsync(password)); setPassword(""); setStep("scan"); }); }}>
            <Field label="Confirm your password" htmlFor="mfa-pw"><Input id="mfa-pw" type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} /></Field>
            <div className="flex gap-2"><Button type="submit" loading={mfa.setup.isPending} disabled={!password}>Continue</Button><Button type="button" variant="ghost" onClick={reset}>Cancel</Button></div>
          </form>
        )}

        {step === "scan" && setup && (
          <form className="space-y-3" noValidate onSubmit={(e) => { e.preventDefault(); void run(async () => { const r = await mfa.enable.mutateAsync(code.trim()); setCodes(r.recovery_codes); setCode(""); setStep("codes"); }); }}>
            <p className="text-sm text-ink-700">Scan this code with your authenticator app, or enter the key by hand. Then type the 6-digit code it shows.</p>
            <div className="flex flex-wrap items-start gap-4">
              <Qr uri={setup.otpauth_uri} />
              <div className="text-sm">
                <p className="text-ink-500">Setup key</p>
                <p className="select-all break-all font-mono" data-testid="mfa-secret">{setup.secret}</p>
              </div>
            </div>
            <div className="max-w-xs">
              <Field label="6-digit code" htmlFor="mfa-enable-code"><Input id="mfa-enable-code" inputMode="numeric" autoComplete="one-time-code" maxLength={8} value={code} onChange={(e) => setCode(e.target.value)} /></Field>
            </div>
            <div className="flex gap-2"><Button type="submit" loading={mfa.enable.isPending} disabled={code.trim().length < 6}>Turn on</Button><Button type="button" variant="ghost" onClick={reset}>Cancel</Button></div>
          </form>
        )}

        {step === "codes" && <RecoveryCodes codes={codes} onDone={() => { setCodes([]); reset(); }} />}

        {(step === "disable" || step === "regenerate") && (
          <form className="max-w-sm space-y-3" noValidate onSubmit={(e) => {
            e.preventDefault();
            void run(async () => {
              if (step === "disable") { await mfa.disable.mutateAsync({ password, code: code.trim() }); reset(); }
              else { const r = await mfa.regenerate.mutateAsync({ password, code: code.trim() }); setCodes(r.recovery_codes); setPassword(""); setCode(""); setStep("codes"); }
            });
          }}>
            <Field label="Password" htmlFor="mfa-act-pw"><Input id="mfa-act-pw" type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} /></Field>
            <Field label="Authenticator or recovery code" htmlFor="mfa-act-code"><Input id="mfa-act-code" autoComplete="one-time-code" value={code} onChange={(e) => setCode(e.target.value)} /></Field>
            <div className="flex gap-2">
              <Button type="submit" variant={step === "disable" ? "danger" : "primary"} loading={mfa.disable.isPending || mfa.regenerate.isPending} disabled={!password || code.trim().length < 6}>
                {step === "disable" ? "Turn off" : "Generate new codes"}
              </Button>
              <Button type="button" variant="ghost" onClick={reset}>Cancel</Button>
            </div>
          </form>
        )}
      </CardContent>
    </Card>
  );
}
