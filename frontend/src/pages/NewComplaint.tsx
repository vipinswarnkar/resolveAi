import { zodResolver } from "@hookform/resolvers/zod";
import { ArrowLeft, ArrowRight, Check, FileUp, FlaskConical, Rocket, Trash2 } from "lucide-react";
import { useRef, useState } from "react";
import { useForm } from "react-hook-form";
import { useNavigate } from "react-router-dom";
import { z } from "zod";
import { ApiError, api } from "@/api/client";
import { useDemoInfo } from "@/api/demo";
import { DEMO_FRONTEND } from "@/demo/flag";
import { uploadEvidence, useCreateComplaint, invalidateComplaint } from "@/api/hooks";
import { CATEGORIES, EVIDENCE_CATEGORIES, type Complaint, type Investigation } from "@/api/types";
import { PageHeader } from "@/components/layout/PageHeader";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Alert } from "@/components/ui/feedback";
import { Field, Input, Select, Textarea } from "@/components/ui/form";
import { ACCEPTED_LABEL, ACCEPTED_TYPES } from "@/lib/uploads";
import { cn, formatBytes, formatDate, formatINR, titleCase } from "@/lib/utils";
import { useQueryClient } from "@tanstack/react-query";

const optionalDate = z.string().optional().refine((v) => !v || /^\d{4}-\d{2}-\d{2}$/.test(v), "Use a valid date");
const today = () => new Date().toISOString().slice(0, 10);
const notFuture = (v?: string) => !v || v <= today();

export const wizardSchema = z.object({
  title: z.string().trim().min(5, "Give the complaint a short title (at least 5 characters)").max(200),
  company_name: z.string().trim().min(2, "Enter the company's name").max(200),
  category: z.string().min(1, "Choose a category"),
  product_or_service: z.string().trim().max(200).optional(),
  description: z.string().trim().min(20, "Describe what happened in at least 20 characters").max(5000),
  order_reference: z.string().trim().max(100).optional(),
  transaction_amount: z.string().optional().refine((v) => !v || (/^\d+(\.\d{1,2})?$/.test(v.replace(/,/g, "")) && Number(v.replace(/,/g, "")) >= 0), "Enter an amount in rupees, for example 4999 or 4999.50"),
  transaction_date: optionalDate.refine(notFuture, "The transaction date cannot be in the future"),
  prior_contact_date: optionalDate.refine(notFuture, "The date cannot be in the future"),
  prior_contact_summary: z.string().trim().max(2000).optional(),
  desired_resolution: z.string().trim().min(3, "Say what outcome you want, for example a full refund").max(1000),
  consumer_phone: z.string().trim().max(30).optional(),
  consumer_address: z.string().trim().max(500).optional(),
});
export type WizardValues = z.infer<typeof wizardSchema>;

const STEPS = [
  { title: "The complaint", fields: ["title", "company_name", "category", "product_or_service"] as const },
  { title: "What happened", fields: ["description", "order_reference", "transaction_amount", "transaction_date"] as const },
  { title: "Earlier contact", fields: ["prior_contact_date", "prior_contact_summary"] as const },
  { title: "Your goal", fields: ["desired_resolution", "consumer_phone", "consumer_address"] as const },
  { title: "Evidence", fields: [] as const },
  { title: "Review", fields: [] as const },
];

interface Picked { file: File; category: string }
const ACCEPT = ACCEPTED_TYPES;

export function NewComplaintPage() {
  const nav = useNavigate();
  const qc = useQueryClient();
  const create = useCreateComplaint();
  const [step, setStep] = useState(0);
  const [files, setFiles] = useState<Picked[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // Kept across retries so a failed upload never creates a second complaint.
  const created = useRef<Complaint | null>(null);
  const [saved, setSaved] = useState(false); // mirrors created.current for rendering (refs must not be read in render)
  const uploaded = useRef<Set<File>>(new Set());
  const inputRef = useRef<HTMLInputElement>(null);

  const { register, trigger, getValues, setValue, setError: setFieldError, formState: { errors } } = useForm<WizardValues>({
    resolver: zodResolver(wizardSchema), mode: "onTouched",
    defaultValues: { category: "", title: "", company_name: "", description: "", desired_resolution: "" },
  });

  async function next() {
    const ok = await trigger([...STEPS[step].fields]);
    if (ok) setStep((s) => Math.min(s + 1, STEPS.length - 1));
  }

  function addFiles(list: FileList | null) {
    if (!list) return;
    // Copy first: the FileList is live and is emptied when the input's value is reset below.
    const picked = Array.from(list).map((file) => ({ file, category: guess(file.name) }));
    setFiles((cur) => [...cur, ...picked]);
    if (inputRef.current) inputRef.current.value = "";
  }

  /** Demo only: fill the form from one of the five sample scenarios. */
  async function fillFromSample(key: string) {
    if (!DEMO_FRONTEND || !key) return;
    setError(null);
    const { scenarioPayload } = await import("@/demo/engine");
    const p = await scenarioPayload(key);
    const set = (name: keyof WizardValues, val: unknown) => setValue(name, val == null ? "" : String(val).replace(/\.00$/, ""), { shouldDirty: true });
    for (const f of ["title", "company_name", "category", "product_or_service", "description", "order_reference", "transaction_amount", "transaction_date", "prior_contact_date", "prior_contact_summary", "desired_resolution"] as const) set(f, p[f]);
    setFiles([]); uploaded.current.clear();
    await trigger();
  }

  /** Demo only: attach the sample evidence that matches what was typed. It is the same text the recorded run was computed from. */
  async function addSampleEvidence() {
    if (!DEMO_FRONTEND) return;
    setError(null);
    const v = getValues();
    const { sampleEvidenceFor } = await import("@/demo/engine");
    const payload = {
      title: v.title, description: v.description, company_name: v.company_name, category: v.category,
      product_or_service: v.product_or_service || null, order_reference: v.order_reference || null,
      transaction_amount: v.transaction_amount ? v.transaction_amount.replace(/,/g, "") : null,
      transaction_date: v.transaction_date || null, desired_resolution: v.desired_resolution,
      prior_contact_date: v.prior_contact_date || null, prior_contact_summary: v.prior_contact_summary || null,
      consumer_phone: v.consumer_phone || null, consumer_address: v.consumer_address || null,
    };
    const list = await sampleEvidenceFor(v.category, `${v.title} ${v.description} ${v.product_or_service ?? ""}`, payload);
    const picked = list.map((f) => ({ file: new File([f.text], f.filename, { type: "text/plain" }), category: f.category }));
    setFiles((cur) => [...cur.filter((c) => !picked.some((p) => p.file.name === c.file.name)), ...picked]);
  }

  async function submit() {
    setError(null);
    setBusy(true);
    try {
      const ok = await trigger();
      if (!ok) {
        const first = STEPS.findIndex((s) => s.fields.some((f) => errors[f]));
        setStep(first >= 0 ? first : 0);
        return;
      }
      const v = getValues();
      if (!created.current) {
        created.current = await create.mutateAsync({
          title: v.title, description: v.description, company_name: v.company_name, category: v.category,
          product_or_service: v.product_or_service || null, order_reference: v.order_reference || null,
          transaction_amount: v.transaction_amount ? v.transaction_amount.replace(/,/g, "") : null,
          transaction_date: v.transaction_date || null, desired_resolution: v.desired_resolution,
          prior_contact_date: v.prior_contact_date || null, prior_contact_summary: v.prior_contact_summary || null,
          consumer_phone: v.consumer_phone || null, consumer_address: v.consumer_address || null,
        });
      }
      setSaved(true);
      const id = created.current.id;
      for (const p of files) {
        if (uploaded.current.has(p.file)) continue;
        await uploadEvidence(id, p.file, p.category);
        uploaded.current.add(p.file);
      }
      // Starts the real workflow; the workspace then shows its live progress.
      await api<Investigation>(`/complaints/${id}/investigate`, { method: "POST" });
      invalidateComplaint(qc, id);
      nav(`/complaints/${id}/investigation`);
    } catch (e) {
      if (e instanceof ApiError && e.status === 422) {
        for (const [f, m] of Object.entries(e.fieldErrors)) setFieldError(f as keyof WizardValues, { message: m });
      }
      if (created.current) {
        setError(`${e instanceof ApiError ? e.message : "Something went wrong"}. Your complaint was saved; press the button again to retry the remaining steps.`);
      } else setError(e instanceof ApiError ? e.message : "Could not reach the server. Check your connection and try again.");
    } finally {
      setBusy(false);
    }
  }

  const v = getValues();
  const last = step === STEPS.length - 1;

  return (
    <>
      <PageHeader title="New complaint" description="Six short steps. You can leave optional fields blank; the agents will tell you what is missing." />

      <ol className="mb-6 flex flex-wrap gap-2" aria-label="Progress">
        {STEPS.map((s, i) => (
          <li key={s.title} aria-current={i === step ? "step" : undefined}
            className={cn("flex items-center gap-2 rounded-full border px-3 py-1 text-xs font-medium",
              i === step ? "border-accent-500 bg-accent-50 text-accent-700" : i < step ? "border-line bg-white text-ink-700" : "border-line bg-white text-ink-400")}>
            <span className={cn("grid size-4 place-items-center rounded-full text-[10px]", i < step ? "bg-ok-600 text-white" : i === step ? "bg-accent-600 text-white" : "bg-surface-2")}>
              {i < step ? <Check className="size-3" aria-hidden /> : i + 1}
            </span>
            {s.title}
          </li>
        ))}
      </ol>

      <Card>
        <CardContent className="space-y-5 py-6">
          {error && <Alert tone="error">{error}</Alert>}

          <div hidden={step !== 0} className="space-y-4">
            {DEMO_FRONTEND && <SamplePicker onPick={(k) => void fillFromSample(k)} />}
            <Field label="Complaint title" htmlFor="title" required error={errors.title?.message} hint="A one-line summary, for example: Refund refused for faulty headphones.">
              <Input id="title" aria-invalid={!!errors.title} {...register("title")} />
            </Field>
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Company" htmlFor="company_name" required error={errors.company_name?.message}>
                <Input id="company_name" aria-invalid={!!errors.company_name} {...register("company_name")} />
              </Field>
              <Field label="Category" htmlFor="category" required error={errors.category?.message}>
                <Select id="category" aria-invalid={!!errors.category} {...register("category")}>
                  <option value="">Choose a category</option>
                  {CATEGORIES.map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}
                </Select>
              </Field>
            </div>
            <Field label="Product or service" htmlFor="product_or_service" error={errors.product_or_service?.message}>
              <Input id="product_or_service" {...register("product_or_service")} />
            </Field>
          </div>

          <div hidden={step !== 1} className="space-y-4">
            <Field label="What happened" htmlFor="description" required error={errors.description?.message} hint="Facts in the order they happened: what you bought, what went wrong, what the company said.">
              <Textarea id="description" rows={6} aria-invalid={!!errors.description} {...register("description")} />
            </Field>
            <div className="grid gap-4 sm:grid-cols-3">
              <Field label="Order or booking reference" htmlFor="order_reference" error={errors.order_reference?.message}>
                <Input id="order_reference" {...register("order_reference")} />
              </Field>
              <Field label="Amount paid (Rs)" htmlFor="transaction_amount" error={errors.transaction_amount?.message}>
                <Input id="transaction_amount" inputMode="decimal" placeholder="4999" aria-invalid={!!errors.transaction_amount} {...register("transaction_amount")} />
              </Field>
              <Field label="Transaction date" htmlFor="transaction_date" error={errors.transaction_date?.message}>
                <Input id="transaction_date" type="date" max={today()} aria-invalid={!!errors.transaction_date} {...register("transaction_date")} />
              </Field>
            </div>
          </div>

          <div hidden={step !== 2} className="space-y-4">
            <Alert tone="info">Grievance bodies generally expect you to have raised the problem with the company first. Your answer here decides which channel is recommended.</Alert>
            <Field label="Date you first contacted the company" htmlFor="prior_contact_date" error={errors.prior_contact_date?.message} hint="Leave blank if you have not contacted them yet.">
              <Input id="prior_contact_date" type="date" max={today()} className="sm:max-w-56" aria-invalid={!!errors.prior_contact_date} {...register("prior_contact_date")} />
            </Field>
            <Field label="What happened when you contacted them" htmlFor="prior_contact_summary" error={errors.prior_contact_summary?.message}>
              <Textarea id="prior_contact_summary" rows={4} {...register("prior_contact_summary")} />
            </Field>
          </div>

          <div hidden={step !== 3} className="space-y-4">
            <Field label="Outcome you want" htmlFor="desired_resolution" required error={errors.desired_resolution?.message} hint="For example: full refund of the amount paid, replacement, or repair under warranty.">
              <Input id="desired_resolution" aria-invalid={!!errors.desired_resolution} {...register("desired_resolution")} />
            </Field>
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Phone" htmlFor="consumer_phone" error={errors.consumer_phone?.message} hint="Appears on your drafted complaint only.">
                <Input id="consumer_phone" type="tel" {...register("consumer_phone")} />
              </Field>
              <Field label="Address" htmlFor="consumer_address" error={errors.consumer_address?.message}>
                <Input id="consumer_address" {...register("consumer_address")} />
              </Field>
            </div>
          </div>

          <div hidden={step !== 4} className="space-y-4">
            {DEMO_FRONTEND ? (
              <div className="space-y-3">
                <Alert tone="info" title="Simulated evidence processing">
                  <p>This demo does not read your files (there is no OCR here). Use the bundled sample evidence: its extraction was computed ahead of time by the backend's mock extractors, and is labelled that way. Files you upload yourself are listed but shown as <em>not read</em>.</p>
                  <Button type="button" size="sm" className="mt-2" onClick={() => void addSampleEvidence()}><FlaskConical />Use sample evidence</Button>
                </Alert>
              </div>
            ) : (
              <p className="text-sm text-ink-600">Upload invoices, receipts, screenshots, emails or warranty cards ({ACCEPTED_LABEL}). Text is extracted and checked against what you wrote.</p>
            )}
            <input ref={inputRef} id="evidence-input" type="file" multiple accept={ACCEPT} className="sr-only" onChange={(e) => addFiles(e.target.files)} />
            <label htmlFor="evidence-input" className="flex cursor-pointer flex-col items-center gap-2 rounded-card border-2 border-dashed border-line-strong bg-surface px-6 py-8 text-center hover:border-accent-500 focus-within:outline-2">
              <FileUp className="size-6 text-accent-600" aria-hidden />
              <span className="text-sm font-medium text-ink-900">Choose files to upload</span>
              <span className="text-xs text-ink-500">Optional, but the more you add the stronger the draft</span>
            </label>
            {files.length > 0 && (
              <ul className="divide-y divide-line rounded-md border border-line">
                {files.map((p, i) => (
                  <li key={`${p.file.name}-${i}`} className="flex flex-wrap items-center gap-3 px-3 py-2 text-sm">
                    <span className="min-w-0 flex-1 truncate font-medium">{p.file.name}</span>
                    <span className="text-xs text-ink-500">{formatBytes(p.file.size)}</span>
                    <Select aria-label={`Category for ${p.file.name}`} className="h-8 w-44" value={p.category}
                      onChange={(e) => setFiles((cur) => cur.map((x, j) => (j === i ? { ...x, category: e.target.value } : x)))}>
                      {EVIDENCE_CATEGORIES.map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}
                    </Select>
                    <Button variant="ghost" size="icon" aria-label={`Remove ${p.file.name}`} onClick={() => setFiles((cur) => cur.filter((_, j) => j !== i))}><Trash2 /></Button>
                  </li>
                ))}
              </ul>
            )}
          </div>

          <div hidden={!last} className="space-y-4">
            <dl className="grid gap-x-6 gap-y-3 text-sm sm:grid-cols-2">
              {([
                ["Title", v.title], ["Company", v.company_name], ["Category", titleCase(v.category)],
                ["Product or service", v.product_or_service], ["Order reference", v.order_reference],
                ["Amount", v.transaction_amount ? formatINR(v.transaction_amount.replace(/,/g, "")) : ""],
                ["Transaction date", v.transaction_date ? formatDate(v.transaction_date) : ""],
                ["Contacted company on", v.prior_contact_date ? formatDate(v.prior_contact_date) : ""],
                ["Outcome wanted", v.desired_resolution], ["Files", files.length ? `${files.length} to upload` : ""],
              ] as [string, string | undefined][]).map(([k, val]) => (
                <div key={k}><dt className="text-xs text-ink-500">{k}</dt><dd className="font-medium text-ink-900">{val || <span className="font-normal text-ink-400">Not provided</span>}</dd></div>
              ))}
            </dl>
            <Alert tone="info" title="What happens next">
              The agents will analyse this and pause if they need more information. Nothing is sent to the company or to any portal; you review and approve the draft first.
            </Alert>
          </div>
        </CardContent>

        <div className="flex items-center justify-between border-t border-line px-5 py-4">
          <Button variant="ghost" onClick={() => setStep((s) => Math.max(0, s - 1))} disabled={step === 0 || busy}><ArrowLeft />Back</Button>
          {last ? (
            <Button onClick={submit} loading={busy}><Rocket />{saved ? "Retry" : "Create and investigate"}</Button>
          ) : (
            <Button onClick={next}>Continue<ArrowRight /></Button>
          )}
        </div>
      </Card>
    </>
  );
}

function guess(name: string): string {
  const n = name.toLowerCase();
  if (/invoice|bill/.test(n)) return "invoice";
  if (/receipt/.test(n)) return "receipt";
  if (/warranty/.test(n)) return "warranty";
  if (/screenshot|screen/.test(n)) return "screenshot";
  if (/\.eml$|mail/.test(n)) return "email";
  if (/order/.test(n)) return "order_confirmation";
  if (/payment|upi|transaction/.test(n)) return "payment_record";
  return "other";
}

/** Demo only: choose one of the sample scenarios to fill the whole form. */
function SamplePicker({ onPick }: { onPick: (key: string) => void }) {
  const info = useDemoInfo();
  const scenarios = info.data?.scenarios ?? [];
  return (
    <div className="rounded-md border border-[#d4cbef] bg-sim-50 p-3 text-sm">
      <label htmlFor="sample-scenario" className="mb-1 flex items-center gap-1.5 font-medium text-[#3d2a80]"><FlaskConical className="size-4" aria-hidden />Fill from a sample scenario</label>
      <Select id="sample-scenario" defaultValue="" onChange={(e) => { onPick(e.target.value); e.target.value = ""; }}>
        <option value="">Choose a scenario, or type your own below…</option>
        {scenarios.map((s) => <option key={s.key} value={s.key}>{s.title} · {s.company_name}</option>)}
      </Select>
    </div>
  );
}
