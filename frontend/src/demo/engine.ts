/* eslint-disable @typescript-eslint/no-explicit-any */
/**
 * The frontend-only demo "backend". With VITE_DEMO_MODE=true, src/api/client.ts hands every request to demoFetch() instead of the
 * network, and this module answers it from recorded fixtures plus the visitor's state in localStorage.
 *
 * What is real and what is not (the UI says the same):
 *  - The fixtures (src/demo/fixtures/*.json) were recorded from the REAL mock-mode backend by backend/scripts/record_demo_fixtures.py:
 *    the same API, rules, evidence extractors and eight-agent LangGraph workflow. They are replayed here; nothing is generated live.
 *  - LangGraph does NOT run in the browser. Agent progress is revealed on a schedule (src/demo/schedule.ts); durations are scheduled.
 *  - The AI text, web research and legal pointers in the fixtures are the backend's mock output: labelled simulated / needs verification.
 *  - Uploaded files are not read. Only the bundled sample evidence has (pre-computed) extraction.
 *  - Nothing is ever filed. The recorded "filing package" is guidance; the visitor records their own reference number.
 */
import { personalize, makeSubs, pickScenario } from "./personalize";
import { PHASE_END, scheduleEvents, timing, retryFor } from "./schedule";
import { load, resetAll, save } from "./store";
import type { ComplaintRec, DraftRec, EvidenceRec, J } from "./types";
import index from "./fixtures/index.json";

export const DEMO_SCENARIOS = index as { key: string; title: string; category: string; company: string }[];
const DEFAULT_SCENARIO = DEMO_SCENARIOS[0]?.key ?? "damaged_ecommerce_product";

const LIMITS = { complaints: 10, evidencePerComplaint: 8, uploadKb: 1024 };
const ALLOWED_EXT = [".pdf", ".png", ".jpg", ".jpeg", ".webp", ".txt", ".csv", ".eml", ".html", ".htm"];

/* ------------------------------------------------------------------------------------------------ small helpers */
class HttpError extends Error {
  constructor(public status: number, public code: string, message: string, public details?: unknown) { super(message); }
}
const fail = (status: number, code: string, message: string, details?: unknown): never => { throw new HttpError(status, code, message, details); };
const notFound = (what = "Not found"): never => fail(404, "not_found", what);

const iso = (ms: number) => new Date(ms).toISOString();
const dayIso = (ms: number) => new Date(ms).toISOString().slice(0, 10);

function hash128(s: string): number[] {
  let h1 = 1779033703, h2 = 3144134277, h3 = 1013904242, h4 = 2773480762;
  for (let i = 0; i < s.length; i++) {
    const k = s.charCodeAt(i);
    h1 = h2 ^ Math.imul(h1 ^ k, 597399067); h2 = h3 ^ Math.imul(h2 ^ k, 2869860233);
    h3 = h4 ^ Math.imul(h3 ^ k, 951274213); h4 = h1 ^ Math.imul(h4 ^ k, 2716044179);
  }
  h1 = Math.imul(h3 ^ (h1 >>> 18), 597399067); h2 = Math.imul(h4 ^ (h2 >>> 22), 2869860233);
  h3 = Math.imul(h1 ^ (h3 >>> 17), 951274213); h4 = Math.imul(h2 ^ (h4 >>> 19), 2716044179);
  return [(h1 ^ h2 ^ h3 ^ h4) >>> 0, (h2 ^ h1) >>> 0, (h3 ^ h1) >>> 0, (h4 ^ h1) >>> 0];
}
/** A stable UUID-shaped id derived from a seed (the same seed always gives the same id). */
function idFrom(seed: string): string {
  const x = hash128(seed).map((n) => n.toString(16).padStart(8, "0")).join("");
  return `${x.slice(0, 8)}-${x.slice(8, 12)}-4${x.slice(13, 16)}-a${x.slice(17, 20)}-${x.slice(20, 32)}`;
}
const newId = (): string => { const s = load(); s.counter += 1; return idFrom(`demo|${s.counter}|${Date.now()}|${Math.random()}`); };

const UUID_RE = /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/g;

/* ------------------------------------------------------------------------------------------------ fixtures */
const loaders = import.meta.glob(["./fixtures/*.json", "!./fixtures/index.json"]) as Record<string, () => Promise<{ default: J }>>;
const raw = new Map<string, Promise<J>>();
function fixture(key: string): Promise<J> {
  let p = raw.get(key);
  if (!p) {
    const loader = loaders[`./fixtures/${key}.json`];
    if (!loader) return Promise.reject(new HttpError(404, "not_found", `Unknown demo scenario: ${key}`));
    p = loader().then((m) => m.default);
    raw.set(key, p);
  }
  return p;
}

/** The recorded scenario with this complaint's ids and the visitor's own wording applied. Cached per complaint. */
const bundles = new Map<string, J>();
async function bundle(rec: ComplaintRec): Promise<J> {
  const ck = `${rec.id}|${rec.scenario}|${rec.subs.length}|${rec.amountTo}`;
  const hit = bundles.get(ck);
  if (hit) return hit;
  const fx = await fixture(rec.scenario);
  const ids = new Map<string, string>([[fx.created.id as string, rec.id]]);
  const text = JSON.stringify(fx).replace(UUID_RE, (m) => { let v = ids.get(m); if (!v) { v = idFrom(`${rec.id}|${m}`); ids.set(m, v); } return v; });
  const out = personalize(JSON.parse(text) as J, rec.subs, rec.amountFrom, rec.amountTo);
  bundles.set(ck, out);
  return out;
}
const sampleId = (rec: ComplaintRec, fxEvidenceId: string) => idFrom(`${rec.id}|${fxEvidenceId}`);

/* ------------------------------------------------------------------------------------------------ users and complaints */
function guestUser(): J {
  const s = load();
  if (s.user) return s.user;
  s.user = {
    id: idFrom(`guest|${Date.now()}|${Math.random()}`), name: "Demo visitor", email: `guest-${Math.random().toString(16).slice(2, 10)}@guest.example.com`,
    email_verified: true, is_admin: false, is_demo: true, demo_expires_at: null, mfa_enabled: false, phone: null,
    notification_prefs: { email_updates: false, follow_up_reminders: false }, created_at: iso(Date.now()),
  };
  return s.user as J;
}

function requireUser(): J {
  const u = load().user;
  if (!u) fail(401, "unauthenticated", "Start the demo to continue.");
  return u as J;
}

function findRec(id: string): ComplaintRec {
  const rec = load().complaints.find((c) => c.id === id);
  if (!rec) notFound("Complaint not found");
  return rec as ComplaintRec;
}

async function addSampleComplaint(scenario: string, at = Date.now()): Promise<ComplaintRec> {
  const s = load();
  if (s.complaints.length >= LIMITS.complaints) fail(409, "demo_limit", `The demo keeps at most ${LIMITS.complaints} complaints. Delete one or reset the demo.`);
  const fx = await fixture(scenario);
  const payload = { ...fx.payload };
  const rec: ComplaintRec = {
    id: newId(), scenario, createdAt: at, updatedAt: at, payload, subs: [], amountFrom: null, amountTo: null,
    evidence: [], drafts: [], followUps: [], seq: 0,
  };
  for (const f of fx.files as J[]) {
    const e = (fx.evidence as J[]).find((x) => x.id === f.evidence_id) as J;
    rec.evidence.push({ id: sampleId(rec, f.evidence_id), kind: "sample", src: f.evidence_id, filename: f.filename, mime: "text/plain", size: e.file_size, category: e.category, createdAt: at + rec.evidence.length * 400 });
  }
  s.complaints.unshift(rec);
  save();
  return rec;
}

/* ------------------------------------------------------------------------------------------------ derived workflow state */
interface Derived {
  phase: "none" | "running" | "awaiting_approval" | "filing" | "done" | "cancelled";
  events: J[];
  executions: J[];
  status: string;
  current: string | null;
  done: Record<string, boolean>;
  draftReady: boolean;
  elapsed: number;
}

const EVIDENCE_PENDING = ["proof of purchase (invoice, receipt, order confirmation or payment record)"];

function attachedSamples(rec: ComplaintRec) { return rec.evidence.filter((e) => e.kind === "sample"); }

/** The evidence agent's result for what is actually attached to THIS complaint (the recording assumes all samples are attached). */
function evidenceResultFor(rec: ComplaintRec, b: J, base: J): J {
  const samples = new Set(attachedSamples(rec).map((e) => e.id));
  const uploads = rec.evidence.filter((e) => e.kind === "upload");
  const docs = (base.documents as J[]).filter((d) => samples.has(d.evidence_id)).map((d) => ({ ...d, simulated_extraction: true }));
  const unread = uploads.map((u) => ({
    evidence_id: u.id, filename: u.filename, doc_type: u.category, companies: [], dates: [], amounts: [], order_ids: [], warranty: null,
    key_statements: [], text_available: false, simulated_extraction: true,
  }));
  const allSamples = (base.documents as J[]).length === docs.length;
  const links = (base.links as J[]).filter((l) => samples.has(l.evidence_id));
  const incons = (base.inconsistencies as J[]).filter((i) => (i.evidence_ids as string[]).some((x) => samples.has(x)));
  let strength = base.overall_strength as string;
  let missing = base.missing_evidence as string[];
  let summary = base.summary as string;
  if (!docs.length) {
    strength = uploads.length ? "low" : "none";
    missing = EVIDENCE_PENDING;
    summary = uploads.length
      ? "Demo mode does not read uploaded files, so nothing could be extracted from them. Add the sample evidence to see the extraction."
      : "No evidence is attached to this complaint yet.";
  } else if (!allSamples) {
    strength = strength === "high" ? "medium" : strength;
    summary = `${docs.length} of the sample documents are attached. ${summary}`;
  }
  void b;
  return { ...base, documents: [...docs, ...unread], links, inconsistencies: incons, missing_evidence: missing, overall_strength: strength, summary };
}

async function derive(rec: ComplaintRec, now = Date.now()): Promise<Derived> {
  const none: Derived = { phase: "none", events: [], executions: [], status: "draft", current: null, done: {}, draftReady: false, elapsed: 0 };
  if (!rec.run) return none;
  const b = await bundle(rec);
  const startedAt = rec.run.startedAt;
  const cancelled = rec.run.cancelledAt != null;
  const el = (cancelled ? (rec.run.cancelledAt as number) : now) - startedAt;
  const T1 = timing("investigate", rec.scenario);
  const evNote = (e: J): string | null => {
    if (e.event_type !== "agent_completed" || e.agent_name !== "evidence") return null;
    const r = evidenceResultFor(rec, b, b.investigated.investigation.evidence_result);
    return `Evidence Intelligence Agent finished: ${(r.documents as J[]).length} document(s) analysed, strength '${r.overall_strength}', ${(r.missing_evidence as string[]).length} missing, ${(r.inconsistencies as J[]).length} flag(s)`;
  };
  const rec1 = scheduleEvents("investigate", rec.scenario, b.investigated.events.events as J[], 1, evNote);
  const allApproved = b.approved.events.events as J[];
  const resumedAt = allApproved.findIndex((e) => e.event_type === "workflow_resumed");
  const rec2 = scheduleEvents("file", rec.scenario, resumedAt >= 0 ? allApproved.slice(resumedAt) : [], rec1.length + 1);
  const T2 = timing("file", rec.scenario);

  const events: J[] = [];
  for (const { offset, ev } of rec1) if (offset <= el) events.push({ ...ev, created_at: iso(startedAt + offset) });
  const p1Done = !cancelled && el >= T1.end;
  const approvedAt = rec.approval?.at;
  let el2 = -1;
  if (approvedAt != null && !cancelled) {
    el2 = now - approvedAt;
    const version = rec.drafts.find((d) => d.id === rec.approval?.draftId)?.version ?? 1;
    for (const { offset, ev } of rec2) {
      if (offset > el2) continue;
      const msg = ev.event_type === "workflow_resumed" ? `Draft v${version} approved by you. Preparing the filing package` : ev.message;
      events.push({ ...ev, message: msg, created_at: iso(approvedAt + offset) });
    }
  }
  if (cancelled) events.push({ id: events.length + 1, event_type: "workflow_cancelled", agent_name: "supervisor", message: "Investigation cancelled by you", payload: null, created_at: iso(rec.run.cancelledAt as number) });

  const done: Record<string, boolean> = {};
  const executions: J[] = [];
  const retry = retryFor(rec.scenario);
  for (const x of b.approved.investigation.executions as J[]) {
    const name = x.agent_name as string;
    const file = name === "filing";
    const w = (file ? T2.windows : T1.windows)[name];
    if (!w) continue;
    const base = file ? approvedAt : startedAt;
    const t = file ? el2 : el;
    if (base == null || t < w[0]) continue;
    const finished = t >= w[1];
    if (finished) done[name] = true;
    const attempt = retry && retry.agent === name && t >= retry.at ? 2 : 1;
    let summary = x.output_summary as string | null;
    if (name === "evidence") summary = evNote({ event_type: "agent_completed", agent_name: "evidence" })?.replace("Evidence Intelligence Agent finished: ", "") ?? summary;
    executions.push({
      ...x, attempt, status: finished ? "completed" : "running", started_at: iso(base + w[0]), completed_at: finished ? iso(base + w[1]) : null,
      output_summary: finished ? summary : null, llm_provider: "demo-simulated", llm_model: "recorded",
    });
  }
  executions.sort((a, c) => String(a.started_at).localeCompare(String(c.started_at)));

  let phase: Derived["phase"], status: string, current: string | null = null;
  if (cancelled) { phase = "cancelled"; status = "cancelled"; }
  else if (!rec.approval) {
    if (!p1Done) { phase = "running"; status = "running"; } else { phase = "awaiting_approval"; status = "awaiting_approval"; }
  } else if (el2 < T2.end) { phase = "filing"; status = "running"; }
  else { phase = "done"; status = "completed"; }
  if (status === "running") current = executions.filter((e) => e.status === "running").map((e) => e.agent_name as string).at(-1) ?? "supervisor";
  const draftReady = !cancelled && (done.drafting === true);
  return { phase, events, executions, status, current, done, draftReady, elapsed: el };
}

async function investigationOut(rec: ComplaintRec, d: Derived): Promise<J> {
  const b = await bundle(rec);
  const src = rec.approval && d.phase === "done" ? b.approved.investigation : b.investigated.investigation;
  const at = rec.run?.startedAt ?? Date.now();
  const gate = (agent: string, v: J | null) => (d.done[agent] ? v : null);
  return {
    id: src.id, complaint_id: rec.id, workflow_status: d.status, current_agent: d.current, is_simulated: true,
    intake_result: gate("intake", src.intake_result),
    evidence_result: gate("evidence", evidenceResultFor(rec, b, src.evidence_result)),
    policy_result: gate("policy", src.policy_result),
    rights_result: gate("rights", src.rights_result),
    eligibility_result: gate("eligibility", src.eligibility_result),
    final_result: d.phase === "awaiting_approval" || d.phase === "filing" || d.phase === "done" ? src.final_result : null,
    missing_information: [], error_message: null, cancel_requested_at: null, resume_count: 0,
    executions: d.executions, sources: d.done.policy ? src.sources : [],
    created_at: iso(at), updated_at: iso(Date.now()),
  };
}

/* ------------------------------------------------------------------------------------------------ drafts */
const BASE_WARNINGS = (b: J) => (b.investigated.draft.validation_warnings as string[]) ?? [];

function baseDraft(rec: ComplaintRec, b: J): J {
  const d = b.investigated.draft;
  const T1 = timing("investigate", rec.scenario);
  const approved = rec.approval?.draftId === d.id;
  return {
    ...d, version: 1, created_at: iso((rec.run?.startedAt ?? Date.now()) + (T1.windows.drafting?.[1] ?? 0)),
    approved_at: approved ? iso(rec.approval!.at) : null,
  };
}

function draftOut(rec: ComplaintRec, r: DraftRec): J {
  return {
    id: r.id, complaint_id: rec.id, version: r.version, draft_type: r.draft_type, content: r.content, origin: r.origin,
    validation_status: r.validation_status, validation_warnings: r.validation_warnings, references: r.references,
    approved_at: rec.approval?.draftId === r.id ? iso(rec.approval.at) : r.approvedAt ? iso(r.approvedAt) : null, created_at: iso(r.createdAt),
  };
}

async function allDrafts(rec: ComplaintRec, d: Derived): Promise<J[]> {
  if (!d.draftReady) return [];
  const b = await bundle(rec);
  return [baseDraft(rec, b), ...rec.drafts.map((r) => draftOut(rec, r))].sort((a, c) => c.version - a.version);
}

function amountsIn(text: string): number[] {
  const out: number[] = [];
  for (const m of text.matchAll(/(?:Rs\.?|INR|₹)\s?([\d,]+(?:\.\d+)?)/gi)) { const n = Number(m[1].replace(/,/g, "")); if (Number.isFinite(n)) out.push(n); }
  return out;
}

/** A small stand-in for the backend's draft validator: it only re-checks that every amount in an edited draft is traceable. */
async function validateEdited(rec: ComplaintRec, content: string): Promise<{ status: string; warnings: string[] }> {
  const b = await bundle(rec);
  const allowed = new Set<number>();
  const add = (n: unknown) => { const v = Number(n); if (Number.isFinite(v)) allowed.add(Math.round(v * 100)); };
  add(rec.payload.transaction_amount);
  amountsIn(String(rec.payload.desired_resolution ?? "")).forEach(add);
  for (const e of attachedSamples(rec)) {
    const detail = (b.evidence_detail as J[]).find((x) => x.id === e.id);
    ((detail?.extracted_info?.amounts as number[]) ?? []).forEach(add);
  }
  const bad = [...new Set(amountsIn(content))].filter((n) => !allowed.has(Math.round(n * 100)));
  const warnings = [...BASE_WARNINGS(b)];
  warnings.push("Demo mode re-checks only the amounts in an edited draft, in your browser. The full validator runs in the backend of the full application.");
  if (bad.length) {
    return { status: "fail", warnings: [`The draft mentions ${bad.map((n) => `Rs ${n.toLocaleString("en-US")}`).join(", ")}, which does not appear in your complaint or your evidence. Remove or correct it before approving.`, ...warnings] };
  }
  return { status: "warn", warnings };
}

/* ------------------------------------------------------------------------------------------------ tracker and submission */
const SUB_TO_STAGE: Record<string, string> = { submitted: "filed", acknowledged: "filed", company_responded: "company_responded", escalated: "escalated", resolved: "resolved", rejected: "resolved" };
const SUB_TO_COMPLAINT: Record<string, string> = { submitted: "submitted", acknowledged: "submitted", company_responded: "submitted", escalated: "escalated", resolved: "resolved", rejected: "resolved" };

function complaintStatus(rec: ComplaintRec, d: Derived): string {
  if (rec.submission) return SUB_TO_COMPLAINT[rec.submission.status] ?? "submitted";
  if (d.phase === "done") return "approved";
  if (d.phase === "awaiting_approval") return "awaiting_approval";
  if (d.phase === "running" || d.phase === "filing") return "investigating";
  return "draft";
}

function complaintOut(rec: ComplaintRec, d: Derived): J {
  const p = rec.payload;
  return {
    id: rec.id, title: p.title, description: p.description, company_name: p.company_name, product_or_service: p.product_or_service ?? null,
    order_reference: p.order_reference ?? null, category: p.category ?? "other",
    transaction_amount: p.transaction_amount != null && p.transaction_amount !== "" ? String(p.transaction_amount) : null,
    transaction_date: p.transaction_date ?? null, desired_resolution: p.desired_resolution ?? null,
    prior_contact_date: p.prior_contact_date ?? null, prior_contact_summary: p.prior_contact_summary ?? null,
    consumer_phone: null, consumer_address: null, status: complaintStatus(rec, d), created_at: iso(rec.createdAt), updated_at: iso(Math.max(rec.updatedAt, rec.run?.startedAt ?? 0)),
  };
}

async function submissionOut(rec: ComplaintRec, d: Derived): Promise<J | null> {
  if (d.phase !== "done" && !rec.submission) return null;
  const b = await bundle(rec);
  const prepared = b.approved.submission;
  const base = { ...prepared, complaint_id: rec.id, created_at: iso(rec.approval?.at ?? Date.now()), updated_at: iso(rec.approval?.at ?? Date.now()), is_simulated: true };
  const s = rec.submission;
  if (!s) return base;
  return { ...base, id: s.id, channel: s.channel, reference_number: s.reference_number, submission_date: s.submission_date, status: s.status, notes: s.notes, company_response: s.company_response, created_at: iso(s.createdAt), updated_at: iso(s.updatedAt), is_simulated: false };
}

async function trackerOut(rec: ComplaintRec, d: Derived): Promise<J> {
  const b = await bundle(rec);
  const followUps = rec.followUps.map((f) => ({ ...f, complaint_id: rec.id }));
  if (d.phase === "none") {
    return { stage: "not_started", channel: null, reference_number: null, submission_date: null, submission_status: null, company_response: null, is_simulated: true, follow_ups: followUps, next_action: "Start the investigation to get a recommended route and a draft.", escalation_recommendation: null };
  }
  if (rec.submission) {
    const s = rec.submission;
    const next: Record<string, string> = {
      submitted: "Wait for the acknowledgement. Check the portal and record any reply from the company here.",
      acknowledged: "Wait for the company's response and record it here.",
      company_responded: "Read the company's response. If it does not resolve the issue, record that and consider escalating.",
      escalated: "Follow the escalation on the portal and keep your documents together.",
      resolved: "Marked as resolved. Keep your records.", rejected: "Marked as closed without a resolution. Consider the escalation guidance.",
    };
    return { stage: SUB_TO_STAGE[s.status] ?? "filed", channel: s.channel, reference_number: s.reference_number, submission_date: s.submission_date, submission_status: s.status, company_response: s.company_response, is_simulated: false, follow_ups: followUps, next_action: next[s.status] ?? "Record updates here.", escalation_recommendation: b.approved.tracker.escalation_recommendation ?? null };
  }
  if (d.phase === "done") return { ...b.approved.tracker, stage: "ready_to_file", is_simulated: true, follow_ups: followUps };
  if (d.phase === "awaiting_approval") return { ...b.investigated.tracker, stage: "awaiting_approval", follow_ups: followUps };
  return { stage: "investigating", channel: null, reference_number: null, submission_date: null, submission_status: null, company_response: null, is_simulated: true, follow_ups: followUps, next_action: "The agents are working. This page updates as they finish.", escalation_recommendation: null };
}

async function timelineOut(rec: ComplaintRec, d: Derived): Promise<J[]> {
  const out: J[] = [];
  const add = (type: string, description: string, at: number, meta: J | null = null) => out.push({ id: idFrom(`${rec.id}|tl|${type}|${at}|${description}`), event_type: type, description, meta, created_at: iso(at) });
  add("complaint_created", "Complaint created", rec.createdAt);
  for (const e of rec.evidence) add("evidence_uploaded", `Evidence uploaded: ${e.filename}`, e.createdAt, { evidence_id: e.id });
  if (rec.run) {
    const T1 = timing("investigate", rec.scenario);
    add("investigation_started", "Investigation started (simulated in the browser)", rec.run.startedAt);
    if (d.draftReady) add("draft_generated", "Draft v1 generated", rec.run.startedAt + (T1.windows.drafting?.[1] ?? 0));
    if (d.phase === "awaiting_approval" || d.phase === "filing" || d.phase === "done") add("awaiting_approval", "Draft ready: waiting for your approval", rec.run.startedAt + T1.end);
    if (rec.run.cancelledAt) add("investigation_cancelled", "Investigation cancelled by you", rec.run.cancelledAt);
  }
  if (rec.approval) {
    const v = rec.drafts.find((x) => x.id === rec.approval?.draftId)?.version ?? 1;
    add("draft_approved", `You approved draft v${v}`, rec.approval.at);
    if (d.phase === "done") {
      add("submission_prepared", "Filing guidance prepared. Nothing was submitted", rec.approval.at + PHASE_END.file);
    }
  }
  for (const dr of rec.drafts) add("draft_generated", `Draft v${dr.version} ${dr.origin === "user_edit" ? "saved from your edit" : "generated"} (${dr.draft_type})`, dr.createdAt);
  if (rec.submission) add("submission_recorded", `You recorded filing reference ${rec.submission.reference_number ?? ""}`.trim(), rec.submission.createdAt);
  return out.sort((a, c) => String(c.created_at).localeCompare(String(a.created_at)));
}

/* ------------------------------------------------------------------------------------------------ evidence */
async function evidenceOut(rec: ComplaintRec, e: EvidenceRec, detail = false): Promise<J> {
  const b = await bundle(rec);
  if (e.kind === "sample") {
    const list = (detail ? b.evidence_detail : b.evidence) as J[];
    const x = list.find((y) => y.id === e.id) as J;
    const meta = { ...(x.meta ?? {}), warnings: ["Demo: this extraction was computed ahead of time from the sample file and is replayed here. The browser did not read the file."] };
    return { ...x, complaint_id: rec.id, category: e.category, created_at: iso(e.createdAt), meta, extraction_status: "completed" };
  }
  return {
    id: e.id, complaint_id: rec.id, original_filename: e.filename, mime_type: e.mime, file_size: e.size, category: e.category,
    extraction_status: "unsupported", extracted_preview: null, extracted_info: null,
    meta: { warnings: ["Demo mode does not read uploaded files. Attach the sample evidence to see how extraction looks."] },
    created_at: iso(e.createdAt), ...(detail ? { extracted_text: null } : {}),
  };
}

async function uploadEvidence(rec: ComplaintRec, form: FormData): Promise<J> {
  const file = form.get("file");
  if (!(file instanceof File)) return fail(422, "validation_error", "Choose a file to upload.", [{ field: "file", message: "A file is required." }]);
  const category = String(form.get("category") ?? "other");
  const name = file.name.replace(/[^\w.\- ]/g, "_").slice(0, 120) || "file";
  const ext = name.slice(name.lastIndexOf(".")).toLowerCase();
  if (!ALLOWED_EXT.includes(ext)) return fail(415, "unsupported_file_type", `This file type is not accepted. Allowed: ${ALLOWED_EXT.join(", ")}.`);
  if (file.size > LIMITS.uploadKb * 1024) return fail(413, "file_too_large", `Files in the demo can be at most ${LIMITS.uploadKb} KB.`);
  if (file.size === 0) return fail(422, "validation_error", "The file is empty.");
  if (rec.evidence.length >= LIMITS.evidencePerComplaint) return fail(409, "demo_limit", `The demo allows at most ${LIMITS.evidencePerComplaint} files per complaint.`);
  const fx = await fixture(rec.scenario);
  // A file whose text is exactly one of the bundled samples is that sample (so its recorded extraction applies); anything else is unread.
  let match: J | undefined;
  if (file.size < 20_000) {
    const text = (await file.text()).trim();
    const same = (f: J, t: string) => f.filename === name && String(personalize(f.text, rec.subs, rec.amountFrom, rec.amountTo)).trim() === t;
    match = (fx.files as J[]).find((f) => same(f, text));
  }
  const at = Date.now();
  let er: EvidenceRec;
  if (match && !rec.evidence.some((x) => x.kind === "sample" && x.src === match!.evidence_id)) {
    const e = (fx.evidence as J[]).find((x) => x.id === match!.evidence_id) as J;
    er = { id: sampleId(rec, match.evidence_id), kind: "sample", src: match.evidence_id, filename: name, mime: "text/plain", size: e.file_size, category, createdAt: at };
  } else {
    er = { id: newId(), kind: "upload", filename: name, mime: file.type || "application/octet-stream", size: file.size, category, createdAt: at };
  }
  rec.evidence.push(er);
  rec.updatedAt = at;
  save();
  return evidenceOut(rec, er);
}

/* ------------------------------------------------------------------------------------------------ routes */
type Ctx = { method: string; path: string; query: URLSearchParams; body: any; form: FormData | null };
type Result = { status?: number; body?: unknown; headers?: Record<string, string>; blob?: { text: string; type: string; filename: string } };

const ok = (body: unknown, status = 200, headers?: Record<string, string>): Result => ({ status, body, headers });

function demoInfo(): J {
  return {
    enabled: true, session_ttl_hours: 0, max_complaints: LIMITS.complaints, max_evidence_per_complaint: LIMITS.evidencePerComplaint, max_upload_kb: LIMITS.uploadKb,
    default_scenario: DEFAULT_SCENARIO,
    scenarios: DEMO_SCENARIOS.map((s) => ({ key: s.key, title: s.title, company_name: s.company, category: s.category, summary: SUMMARY[s.key] ?? s.title, evidence_files: FILES[s.key] ?? [] })),
  };
}

const SUMMARY: Record<string, string> = {
  damaged_ecommerce_product: "A dinner set arrives broken and the seller refuses a replacement without an unboxing video.",
  refund_not_received: "A returned pair of shoes, a promised refund that never arrives, and a bank credit that does not match.",
  defective_electronic_product: "A smartwatch battery swells inside the warranty period and the service centre blames the charger.",
  service_not_delivered: "A paid online course is never activated. Shows the supervisor retrying a research agent after a simulated timeout.",
  misleading_advertisement: "'Free installation' is advertised, then charged at delivery. The order number does not match across documents.",
};
const FILES: Record<string, string[]> = {
  damaged_ecommerce_product: ["order_confirmation.txt", "delivery_note.txt", "support_reply.txt"],
  refund_not_received: ["order_invoice.txt", "refund_promise.txt", "bank_statement.txt"],
  defective_electronic_product: ["invoice.txt", "warranty_card.txt", "service_ticket.txt"],
  service_not_delivered: ["payment_record.txt", "welcome_email.txt"],
  misleading_advertisement: ["advert_screenshot.txt", "installation_receipt.txt", "support_email.txt"],
};

/** Longer than the slowest scenario's investigate window (10.6 s x 1.11 + 1.5 s retry shift). */
const PRERUN_AGE_MS = 15_000;

async function startSession(body: J): Promise<Result> {
  const user = guestUser();
  const s = load();
  const scenario = DEMO_SCENARIOS.some((x) => x.key === body?.scenario) ? (body.scenario as string) : DEFAULT_SCENARIO;
  let rec = s.complaints.find((c) => c.scenario === scenario && c.subs.length === 0);
  if (!rec) rec = await addSampleComplaint(scenario);
  // "Explore a sample investigation": a run that started long enough ago to be complete, so the report is there at once.
  // The agents' output is the same recorded output; only the schedule is skipped. It is never applied to a run the visitor started.
  if (body?.prerun === true && !rec.run) { rec.run = { startedAt: Date.now() - PRERUN_AGE_MS }; rec.updatedAt = Date.now(); }
  save();
  return ok({ user, tokens: { access_token: "demo-access", refresh_token: "demo-refresh", token_type: "bearer" }, complaint_id: rec.id }, 201);
}

async function createComplaint(body: J): Promise<Result> {
  requireUser();
  const s = load();
  const errors: { field: string; message: string }[] = [];
  const title = String(body.title ?? "").trim(), description = String(body.description ?? "").trim(), company = String(body.company_name ?? "").trim();
  if (title.length < 3) errors.push({ field: "title", message: "Give the complaint a title (at least 3 characters)." });
  if (description.length < 10) errors.push({ field: "description", message: "Describe what happened (at least 10 characters)." });
  if (!company) errors.push({ field: "company_name", message: "Enter the company's name." });
  if (body.transaction_amount != null && body.transaction_amount !== "" && !(Number(body.transaction_amount) >= 0)) errors.push({ field: "transaction_amount", message: "Enter the amount as a number." });
  if (errors.length) return fail(422, "validation_error", "Please correct the highlighted fields.", errors);
  if (s.complaints.length >= LIMITS.complaints) return fail(409, "demo_limit", `The demo keeps at most ${LIMITS.complaints} complaints. Delete one or reset the demo.`);
  const scenario = pickScenario(String(body.category ?? "other"), `${title} ${description} ${body.product_or_service ?? ""}`);
  const fx = await fixture(scenario);
  const payload = { ...fx.payload, ...Object.fromEntries(Object.entries(body).filter(([, v]) => v !== undefined)), title, description, company_name: company };
  const { subs, amountFrom, amountTo } = makeSubs(fx.payload, payload);
  const at = Date.now();
  const rec: ComplaintRec = { id: newId(), scenario, createdAt: at, updatedAt: at, payload, subs, amountFrom, amountTo, evidence: [], drafts: [], followUps: [], seq: 0 };
  s.complaints.unshift(rec);
  save();
  return ok(complaintOut(rec, await derive(rec)), 201);
}

async function sampleFilesOf(rec: ComplaintRec): Promise<{ filename: string; category: string; text: string }[]> {
  const fx = await fixture(rec.scenario);
  return (fx.files as J[]).map((f) => ({
    filename: f.filename, text: personalize(f.text as string, rec.subs, rec.amountFrom, rec.amountTo),
    category: ((fx.evidence as J[]).find((e) => e.id === f.evidence_id) as J).category,
  }));
}

/** The complaint form values of one sample scenario, for the wizard's "fill from a sample" button. */
export async function scenarioPayload(key: string): Promise<J> {
  return { ...(await fixture(key)).payload };
}

export async function sampleEvidenceFor(category: string, text: string, payload: J): Promise<{ filename: string; category: string; text: string }[]> {
  const scenario = pickScenario(category, text);
  const fx = await fixture(scenario);
  const { subs, amountFrom, amountTo } = makeSubs(fx.payload, payload);
  return (fx.files as J[]).map((f) => ({
    filename: f.filename, text: personalize(f.text as string, subs, amountFrom, amountTo),
    category: ((fx.evidence as J[]).find((e) => e.id === f.evidence_id) as J).category,
  }));
}

async function handle(c: Ctx): Promise<Result> {
  const { method, path, query, body } = c;
  const seg = path.split("/").filter(Boolean);

  /* ---- public ---- */
  if (path === "/demo/info" && method === "GET") return ok(demoInfo());
  if (path === "/demo/session" && method === "POST") return startSession(body ?? {});
  if (seg[0] === "auth") {
    if (path === "/auth/refresh") return load().user ? ok({ access_token: "demo-access", refresh_token: "demo-refresh", token_type: "bearer" }) : fail(401, "unauthenticated", "No demo session.");
    if (path === "/auth/logout") return { status: 204 };
    if (["/auth/login", "/auth/register", "/auth/mfa/verify"].includes(path)) return fail(403, "registration_closed", "Sign-in is not available in the interactive demo. Use 'Start Interactive Demo'.");
    if (["/auth/forgot-password", "/auth/reset-password", "/auth/verify-email"].includes(path)) return fail(403, "demo_restricted", "Not available in the interactive demo.");
  }

  /* ---- everything below needs a demo session ---- */
  const user = requireUser();
  if (path === "/auth/me" && method === "GET") return ok(user);
  if (seg[0] === "auth" || seg[0] === "admin") return fail(403, "demo_restricted", "This is not available in the interactive demo.");

  if (path === "/demo/reset" && method === "POST") {
    resetAll();
    const u = guestUser();
    void u;
    const scenario = DEMO_SCENARIOS.some((x) => x.key === body?.scenario) ? (body.scenario as string) : DEFAULT_SCENARIO;
    const rec = await addSampleComplaint(scenario);
    return ok({ complaint_id: rec.id });
  }
  if (path === "/demo/samples" && method === "POST") {
    const scenario = DEMO_SCENARIOS.some((x) => x.key === body?.scenario) ? (body.scenario as string) : DEFAULT_SCENARIO;
    const rec = await addSampleComplaint(scenario);
    return ok({ complaint_id: rec.id }, 201);
  }

  const s = load();

  if (path === "/dashboard/summary") return dashboard();

  if (path === "/complaints" && method === "GET") return listComplaints(query);
  if (path === "/complaints" && method === "POST") return createComplaint(body ?? {});

  if (path === "/evidence" && method === "GET") return vault(query);
  if (seg[0] === "evidence" && seg[1]) return evidenceById(seg[1], seg[2], method, body, query);

  if (seg[0] === "complaints" && seg[1]) {
    const rec = findRec(seg[1]);
    const sub = seg.slice(2).join("/");
    return complaintRoute(rec, sub, method, c);
  }
  void s;
  return notFound("Unknown demo endpoint");
}

async function listComplaints(q: URLSearchParams): Promise<Result> {
  const s = load();
  const rows = await Promise.all(s.complaints.map(async (r) => complaintOut(r, await derive(r))));
  const text = (q.get("q") ?? "").toLowerCase();
  let items = rows.filter((r) => (!text || `${r.title} ${r.company_name}`.toLowerCase().includes(text)) && (!q.get("status") || r.status === q.get("status")) && (!q.get("category") || r.category === q.get("category")));
  const sort = q.get("sort") ?? "created_at", dir = q.get("order") === "asc" ? 1 : -1;
  items = items.sort((a, b) => {
    const x = a[sort] ?? "", y = b[sort] ?? "";
    return (sort === "transaction_amount" ? Number(x) - Number(y) : String(x).localeCompare(String(y))) * dir;
  });
  const page = Math.max(1, Number(q.get("page") ?? 1)), size = Math.min(100, Math.max(1, Number(q.get("page_size") ?? 20)));
  const slice = items.slice((page - 1) * size, page * size).map((r) => ({ id: r.id, title: r.title, company_name: r.company_name, category: r.category, transaction_amount: r.transaction_amount, status: r.status, created_at: r.created_at, updated_at: r.updated_at }));
  return ok({ items: slice, total: items.length, page, page_size: size });
}

async function dashboard(): Promise<Result> {
  const s = load();
  const states = await Promise.all(s.complaints.map(async (r) => ({ r, d: await derive(r) })));
  const dist = new Map<string, number>();
  let awaiting = 0, resolved = 0, active = 0, pending = 0, overdue = 0;
  const today = dayIso(Date.now());
  const activity: J[] = [];
  for (const { r, d } of states) {
    const st = complaintStatus(r, d);
    dist.set(st, (dist.get(st) ?? 0) + 1);
    if (st === "awaiting_approval") awaiting++;
    if (st === "resolved") resolved++;
    if (!["resolved", "closed"].includes(st)) active++;
    for (const f of r.followUps) if (!f.completed) { pending++; if (f.due_date && f.due_date < today) overdue++; }
    for (const e of (await timelineOut(r, d)).slice(0, 4)) activity.push({ complaint_id: r.id, complaint_title: r.payload.title, event_type: e.event_type, description: e.description, created_at: e.created_at });
  }
  activity.sort((a, b) => String(b.created_at).localeCompare(String(a.created_at)));
  return ok({ total_complaints: s.complaints.length, active_complaints: active, awaiting_approval: awaiting, resolved_complaints: resolved, pending_follow_ups: pending, overdue_follow_ups: overdue, status_distribution: [...dist].map(([status, count]) => ({ status, count })), recent_activity: activity.slice(0, 8) });
}

async function vault(q: URLSearchParams): Promise<Result> {
  const s = load();
  const all: J[] = [];
  for (const r of s.complaints) for (const e of r.evidence) all.push({ ...(await evidenceOut(r, e)), complaint_title: r.payload.title });
  const text = (q.get("q") ?? "").toLowerCase();
  const rows = all.filter((e) => (!text || String(e.original_filename).toLowerCase().includes(text) || String(e.extracted_preview ?? "").toLowerCase().includes(text)) && (!q.get("category") || e.category === q.get("category")) && (!q.get("extraction_status") || e.extraction_status === q.get("extraction_status")))
    .sort((a, b) => String(b.created_at).localeCompare(String(a.created_at)));
  const limit = Number(q.get("limit") ?? 20), offset = Number(q.get("offset") ?? 0);
  return ok(rows.slice(offset, offset + limit), 200, { "X-Total-Count": String(rows.length) });
}

async function evidenceById(id: string, tail: string | undefined, method: string, body: any, _q: URLSearchParams): Promise<Result> {
  const s = load();
  const rec = s.complaints.find((r) => r.evidence.some((e) => e.id === id));
  const er = rec?.evidence.find((e) => e.id === id);
  if (!rec || !er) return notFound("Evidence not found");
  if (tail === "download") {
    const files = await sampleFilesOf(rec);
    const f = er.kind === "sample" ? files.find((x) => x.filename === er.filename || (rec.evidence.find((e) => e.id === id) && x.filename === er.filename)) : null;
    const text = f?.text ?? `${er.filename}\n\nThis file was added in the interactive demo. Its contents are not stored: the demo keeps only the file name, size and category in your browser.\n`;
    return { blob: { text, type: "text/plain", filename: er.filename } };
  }
  if (tail === "reprocess" && method === "POST") return ok(await evidenceOut(rec, er));
  if (method === "GET") return ok(await evidenceOut(rec, er, true));
  if (method === "PATCH") {
    if (body?.category) { er.category = String(body.category); rec.updatedAt = Date.now(); save(); }
    return ok(await evidenceOut(rec, er));
  }
  if (method === "DELETE") { rec.evidence = rec.evidence.filter((e) => e.id !== id); save(); return { status: 204 }; }
  return notFound();
}

async function complaintRoute(rec: ComplaintRec, sub: string, method: string, c: Ctx): Promise<Result> {
  const d = await derive(rec);
  const b = await bundle(rec);
  const now = Date.now();

  if (sub === "") {
    if (method === "GET") return ok(complaintOut(rec, d));
    if (method === "PATCH") {
      const allowed = ["title", "description", "company_name", "product_or_service", "order_reference", "category", "transaction_amount", "transaction_date", "desired_resolution", "prior_contact_date", "prior_contact_summary"];
      for (const k of allowed) if (k in (c.body ?? {})) rec.payload[k] = c.body[k];
      rec.updatedAt = now; save();
      return ok(complaintOut(rec, d));
    }
    if (method === "DELETE") { const s = load(); s.complaints = s.complaints.filter((x) => x.id !== rec.id); save(); return { status: 204 }; }
  }
  if (sub === "timeline") return ok(await timelineOut(rec, d));

  if (sub === "evidence") {
    if (method === "GET") return ok(await Promise.all(rec.evidence.map((e) => evidenceOut(rec, e))));
    if (method === "POST") { if (!c.form) return fail(422, "validation_error", "Upload a file."); return ok(await uploadEvidence(rec, c.form), 201); }
  }

  /* ---- investigation ---- */
  if (sub === "investigate" && method === "POST") {
    if (d.phase === "running" || d.phase === "filing") return fail(409, "conflict", "An investigation is already running for this complaint.");
    const s = load();
    if (s.complaints.reduce((n, r) => n + (r.run ? 1 : 0), 0) >= LIMITS.complaints * 2) return fail(409, "demo_limit", "Demo limit reached. Reset the demo to continue.");
    rec.run = { startedAt: now }; rec.approval = undefined; rec.drafts = []; rec.submission = undefined; rec.followUps = []; rec.updatedAt = now; save();
    return ok(await investigationOut(rec, await derive(rec, now)), 202);
  }
  if (sub === "investigation") {
    if (!rec.run) return notFound("No investigation yet");
    return ok(await investigationOut(rec, d));
  }
  if (sub === "investigation/events") {
    if (!rec.run) return notFound("No investigation yet");
    const after = Number(c.query.get("after") ?? 0);
    const events = d.events.filter((e) => e.id > after);
    return ok({ investigation_id: b.investigated.investigation.id, workflow_status: d.status, current_agent: d.current, events, last_event_id: d.events.at(-1)?.id ?? 0 });
  }
  if (sub === "investigation/cancel" && method === "POST") {
    if (!rec.run || !["running", "awaiting_approval", "filing"].includes(d.phase)) return fail(409, "conflict", "There is no active investigation to cancel.");
    rec.run.cancelledAt = now; rec.updatedAt = now; save();
    return ok(await investigationOut(rec, await derive(rec, now)));
  }
  if (sub === "investigation/resume" && method === "POST") {
    if (d.phase !== "cancelled") return fail(409, "conflict", "Only a cancelled investigation can be resumed.");
    rec.run = { startedAt: now }; rec.updatedAt = now; save();
    return ok(await investigationOut(rec, await derive(rec, now)), 202);
  }
  if (sub === "investigation/answers") return fail(409, "conflict", "The investigation is not waiting for answers.");

  /* ---- drafts ---- */
  if (sub === "draft" || sub === "drafts") {
    if (!rec.run) return notFound("No draft yet");
    const list = await allDrafts(rec, d);
    if (sub === "drafts") return list.length ? ok(list) : notFound("No draft yet");
    if (method === "GET") return list.length ? ok(list[0]) : notFound("No draft yet");
    if (!list.length) return fail(409, "conflict", "The draft is not ready yet.");
    const current = list[0];
    if (method === "POST") {
      const type = (c.body?.draft_type as string | undefined) ?? current.draft_type;
      const alt = (b.alt_drafts as J)[type];
      if (!alt) return fail(422, "validation_error", "Unknown draft type.", [{ field: "draft_type", message: "Choose one of the listed draft types." }]);
      const r: DraftRec = { id: newId(), version: current.version + 1, draft_type: type, content: alt.content, origin: "ai", validation_status: alt.validation_status, validation_warnings: alt.validation_warnings ?? [], references: alt.references ?? null, createdAt: now };
      rec.drafts.push(r); rec.updatedAt = now; save();
      return ok(draftOut(rec, r), 201);
    }
    if (method === "PATCH") {
      const content = String(c.body?.content ?? "");
      if (content.trim().length < 50) return fail(422, "validation_error", "The draft is too short.", [{ field: "content", message: "The draft needs at least 50 characters." }]);
      if (content.length > 30000) return fail(422, "validation_error", "The draft is too long.", [{ field: "content", message: "The draft can be at most 30,000 characters." }]);
      const v = await validateEdited(rec, content);
      const r: DraftRec = { id: newId(), version: current.version + 1, draft_type: current.draft_type, content, origin: "user_edit", validation_status: v.status, validation_warnings: v.warnings, references: current.references ?? null, createdAt: now };
      rec.drafts.push(r); rec.updatedAt = now; save();
      return ok(draftOut(rec, r), 201);
    }
  }
  if (sub === "draft/export" && method === "GET") {
    const list = await allDrafts(rec, d);
    const version = Number(c.query.get("version") ?? 0);
    const draft = list.find((x) => x.version === version) ?? list[0];
    if (!draft) return notFound("No draft yet");
    return { blob: { text: draft.content, type: "text/plain", filename: `complaint-v${draft.version}.txt` } };
  }
  if (sub === "approve-draft" && method === "POST") {
    if (d.phase !== "awaiting_approval") return fail(409, "conflict", "Nothing is waiting for your approval right now.");
    const list = await allDrafts(rec, d);
    const target = list.find((x) => x.id === c.body?.draft_id);
    if (!target) return notFound("Draft not found");
    if (target.validation_status === "fail") return fail(409, "validation_failed", "This draft failed its checks and cannot be approved. Fix the problems listed under Checks first.");
    rec.approval = { at: now, draftId: target.id }; rec.updatedAt = now; save();
    return ok({ draft: { ...target, approved_at: iso(now) }, workflow_status: "running" });
  }

  /* ---- submission and tracker ---- */
  if (sub === "tracker") return ok(await trackerOut(rec, d));
  if (sub === "submission") {
    if (method === "GET") { const out = await submissionOut(rec, d); return out ? ok(out) : notFound("Nothing has been prepared yet"); }
    if (method === "POST") return recordSubmission(rec, d, c.body ?? {}, b);
    if (method === "PATCH") return updateSubmission(rec, c.body ?? {}, d);
  }
  if (sub === "submission/simulate") return fail(409, "demo_restricted", "ResolveAI never submits to a government portal, and the interactive demo does not invent filing confirmations. File on the portal yourself and record your own reference number.");
  if (sub === "follow-ups" && method === "POST") {
    const note = String(c.body?.note ?? "").trim();
    if (!note) return fail(422, "validation_error", "Write what you want to be reminded about.", [{ field: "note", message: "A note is required." }]);
    const f = { id: newId(), kind: String(c.body?.kind ?? "reminder"), note, due_date: c.body?.due_date ?? null, completed: false, created_at: iso(now) };
    rec.followUps.push(f); rec.updatedAt = now; save();
    return ok({ ...f, complaint_id: rec.id }, 201);
  }
  if (seg2(sub, "follow-ups") && method === "PATCH") {
    const f = rec.followUps.find((x) => x.id === sub.split("/")[1]);
    if (!f) return notFound("Follow-up not found");
    f.completed = !!c.body?.completed; rec.updatedAt = now; save();
    return ok({ ...f, complaint_id: rec.id });
  }
  return notFound("Unknown demo endpoint");
}
const seg2 = (sub: string, first: string) => sub.startsWith(`${first}/`);

async function recordSubmission(rec: ComplaintRec, d: Derived, body: J, b: J): Promise<Result> {
  if (d.phase !== "done") return fail(409, "conflict", "Approve the draft and let the filing guidance finish before recording a filing.");
  if (rec.submission) return fail(409, "conflict", "A filing is already recorded for this complaint.");
  const ref = String(body.reference_number ?? "").trim();
  const errors: { field: string; message: string }[] = [];
  if (ref.length < 2) errors.push({ field: "reference_number", message: "Enter the reference number the portal gave you (at least 2 characters)." });
  if (!/^\d{4}-\d{2}-\d{2}$/.test(String(body.submission_date ?? ""))) errors.push({ field: "submission_date", message: "Enter the date you filed." });
  if (errors.length) return fail(422, "validation_error", "Please correct the highlighted fields.", errors);
  const now = Date.now();
  const prepared = b.approved.submission;
  rec.submission = { id: newId(), channel: body.channel ?? prepared.channel, reference_number: ref, submission_date: body.submission_date, status: "submitted", notes: body.notes ?? null, company_response: null, createdAt: now, updatedAt: now };
  const plan = (prepared.preparation?.follow_up_plan as { after_days: number; action: string }[]) ?? [];
  const base = Date.parse(`${body.submission_date}T00:00:00Z`);
  for (const p of plan) rec.followUps.push({ id: newId(), kind: "check_status", note: p.action, due_date: dayIso(base + p.after_days * 86400_000), completed: false, created_at: iso(now) });
  rec.updatedAt = now; save();
  return ok(await submissionOut(rec, d), 201);
}

async function updateSubmission(rec: ComplaintRec, body: J, d: Derived): Promise<Result> {
  if (!rec.submission) return notFound("No filing has been recorded yet");
  const s = rec.submission;
  if (body.status) s.status = String(body.status);
  if (body.reference_number != null) s.reference_number = String(body.reference_number);
  if (body.notes != null) s.notes = String(body.notes);
  if (body.company_response != null) s.company_response = String(body.company_response);
  s.updatedAt = Date.now(); rec.updatedAt = s.updatedAt; save();
  return ok(await submissionOut(rec, d));
}

/* ------------------------------------------------------------------------------------------------ entry point */
const ERR_STATUS_TEXT: Record<number, string> = { 401: "Unauthorized", 403: "Forbidden", 404: "Not Found", 409: "Conflict", 413: "Payload Too Large", 415: "Unsupported Media Type", 422: "Unprocessable Entity" };

/** A drop-in for fetch(): same inputs the API client would send, a real Response out, and no network involved. */
export async function demoFetch(url: URL, init: RequestInit = {}): Promise<Response> {
  const method = (init.method ?? "GET").toUpperCase();
  const path = url.pathname.replace(/^\/api\/v1/, "") || "/";
  let body: any, form: FormData | null = null;
  if (init.body instanceof FormData) form = init.body;
  else if (typeof init.body === "string" && init.body) { try { body = JSON.parse(init.body); } catch { body = undefined; } }
  try {
    // A tiny pause so loading states are visible and the UI behaves as it would against a network.
    await new Promise((r) => setTimeout(r, 60));
    const r = await handle({ method, path, query: url.searchParams, body, form });
    if (r.blob) return new Response(r.blob.text, { status: 200, headers: { "Content-Type": r.blob.type, "Content-Disposition": `attachment; filename="${r.blob.filename}"` } });
    if (r.status === 204) return new Response(null, { status: 204 });
    return new Response(JSON.stringify(r.body ?? null), { status: r.status ?? 200, headers: { "Content-Type": "application/json", ...(r.headers ?? {}) } });
  } catch (e) {
    if (e instanceof HttpError) {
      return new Response(JSON.stringify({ error: { code: e.code, message: e.message, details: e.details } }), { status: e.status, statusText: ERR_STATUS_TEXT[e.status], headers: { "Content-Type": "application/json" } });
    }
    return new Response(JSON.stringify({ error: { code: "demo_engine_error", message: "The demo engine hit an unexpected problem. Reset the demo and try again." } }), { status: 500, headers: { "Content-Type": "application/json" } });
  }
}

/** Forget everything the demo stored in this browser. */
export function clearDemoData(): void { resetAll(); bundles.clear(); }
