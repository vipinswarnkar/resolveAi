/* eslint-disable @typescript-eslint/no-explicit-any */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { DEMO_SCENARIOS, clearDemoData, demoFetch } from "./engine";
import { _forget } from "./store";

let clock = 1_800_000_000_000;
const tick = (ms: number) => { clock += ms; };

async function call(method: string, path: string, body?: unknown, form?: FormData): Promise<{ status: number; json: any; headers: Headers }> {
  const url = new URL(`http://demo.test/api/v1${path}`);
  const init: RequestInit = { method, body: form ?? (body === undefined ? undefined : JSON.stringify(body)) };
  const r = await demoFetch(url, init);
  const text = await r.text();
  let json: any;
  try { json = text ? JSON.parse(text) : null; } catch { json = text; }
  return { status: r.status, json, headers: r.headers };
}

beforeEach(() => {
  clock = 1_800_000_000_000;
  vi.spyOn(Date, "now").mockImplementation(() => clock);
  localStorage.clear(); _forget(); clearDemoData();
});
afterEach(() => { vi.restoreAllMocks(); });

async function startSample(scenario: string) {
  const s = await call("POST", "/demo/session", { scenario });
  expect(s.status).toBe(201);
  return s.json.complaint_id as string;
}

describe("frontend-only demo engine", () => {
  it("has the five required scenarios", () => {
    expect(DEMO_SCENARIOS.map((s) => s.key).sort()).toEqual([
      "damaged_ecommerce_product", "defective_electronic_product", "misleading_advertisement", "refund_not_received", "service_not_delivered",
    ]);
  });

  it("refuses protected calls without a session, and sign-in and registration", async () => {
    expect((await call("GET", "/complaints")).status).toBe(401);
    expect((await call("POST", "/auth/login", { email: "a@b.c", password: "x" })).status).toBe(403);
    expect((await call("POST", "/auth/register", {})).status).toBe(403);
    expect((await call("GET", "/demo/info")).json.enabled).toBe(true);
  });

  it("runs the whole journey on a schedule: eight agents, draft, validation, approval, filing guidance, tracking, reset", async () => {
    const id = await startSample("damaged_ecommerce_product");
    expect((await call("GET", "/auth/me")).json.is_demo).toBe(true);
    expect((await call("GET", `/complaints/${id}/evidence`)).json).toHaveLength(3);
    expect((await call("GET", `/complaints/${id}/investigation`)).status).toBe(404);
    expect((await call("GET", `/complaints/${id}/draft`)).status).toBe(404);

    expect((await call("POST", `/complaints/${id}/investigate`)).status).toBe(202);
    expect((await call("POST", `/complaints/${id}/investigate`)).status).toBe(409);
    tick(3000);
    const mid = (await call("GET", `/complaints/${id}/investigation`)).json;
    expect(mid.workflow_status).toBe("running");
    expect(mid.intake_result).not.toBeNull();
    expect(mid.eligibility_result).toBeNull();
    expect(mid.executions.some((e: any) => e.status === "running")).toBe(true);
    expect(mid.final_result).toBeNull();
    expect((await call("GET", `/complaints/${id}/draft`)).status).toBe(404);
    expect((await call("POST", `/complaints/${id}/approve-draft`, { draft_id: "x" })).status).toBe(409);

    tick(11000);
    const inv = (await call("GET", `/complaints/${id}/investigation`)).json;
    expect(inv.workflow_status).toBe("awaiting_approval");
    expect(inv.executions.map((e: any) => e.agent_name).sort()).toEqual(["drafting", "eligibility", "evidence", "intake", "policy", "rights"]);
    expect(inv.executions.every((e: any) => e.status === "completed" && e.completed_at > e.started_at)).toBe(true);
    expect(inv.eligibility_result.recommended_channel).toBe("nch");
    const events = (await call("GET", `/complaints/${id}/investigation/events?after=0`)).json;
    expect(events.workflow_status).toBe("awaiting_approval");
    expect(events.events[0].id).toBe(1);
    expect(events.events.at(-1).event_type).toBe("workflow_paused");
    const after = (await call("GET", `/complaints/${id}/investigation/events?after=${events.last_event_id}`)).json;
    expect(after.events).toEqual([]);
    expect((await call("GET", `/complaints/${id}/tracker`)).json.stage).toBe("awaiting_approval");
    expect((await call("GET", `/complaints/${id}`)).json.status).toBe("awaiting_approval");

    // an edit that introduces an amount found nowhere fails validation and cannot be approved
    const draft = (await call("GET", `/complaints/${id}/draft`)).json;
    const bad = await call("PATCH", `/complaints/${id}/draft`, { content: `${draft.content}\nI also paid Rs 99,999 for an unrelated item.` });
    expect(bad.status).toBe(201);
    expect(bad.json.validation_status).toBe("fail");
    expect(bad.json.origin).toBe("user_edit");
    expect((await call("POST", `/complaints/${id}/approve-draft`, { draft_id: bad.json.id })).status).toBe(409);
    expect((await call("PATCH", `/complaints/${id}/draft`, { content: "too short" })).json.error.details[0].field).toBe("content");

    const good = (await call("PATCH", `/complaints/${id}/draft`, { content: `${draft.content}\nPlease respond in writing.` })).json;
    expect(good.validation_status).toBe("warn");
    expect(good.version).toBe(3);
    const regenerated = (await call("POST", `/complaints/${id}/draft`, { draft_type: "escalation_letter" })).json;
    expect(regenerated.draft_type).toBe("escalation_letter");
    expect((await call("GET", `/complaints/${id}/drafts`)).json.map((d: any) => d.version)).toEqual([4, 3, 2, 1]);

    const ap = await call("POST", `/complaints/${id}/approve-draft`, { draft_id: good.id });
    expect(ap.status).toBe(200);
    expect(ap.json.draft.approved_at).toBeTruthy();
    expect((await call("GET", `/complaints/${id}/investigation`)).json.workflow_status).toBe("running");
    expect((await call("GET", `/complaints/${id}/submission`)).status).toBe(404);
    tick(4000);
    const done = (await call("GET", `/complaints/${id}/investigation`)).json;
    expect(done.workflow_status).toBe("completed");
    expect(done.executions.map((e: any) => e.agent_name)).toContain("filing");
    const sub = (await call("GET", `/complaints/${id}/submission`)).json;
    expect(sub.status).toBe("prepared");
    expect(sub.reference_number).toBeNull();
    expect(sub.is_simulated).toBe(true);
    expect(sub.preparation.requires_user_submission).toBe(true);
    expect((await call("GET", `/complaints/${id}/tracker`)).json.stage).toBe("ready_to_file");

    // no invented filing confirmation: the simulate endpoint is refused, and recording needs the visitor's own reference
    expect((await call("POST", `/complaints/${id}/submission/simulate`)).status).toBe(409);
    expect((await call("POST", `/complaints/${id}/submission`, { reference_number: "x", submission_date: "" })).status).toBe(422);
    expect((await call("POST", `/complaints/${id}/submission`, { reference_number: "NCH-MY-REF-1", submission_date: "2026-12-23" })).status).toBe(201);
    const tr = (await call("GET", `/complaints/${id}/tracker`)).json;
    expect(tr.stage).toBe("filed");
    expect(tr.reference_number).toBe("NCH-MY-REF-1");
    expect(tr.follow_ups.length).toBeGreaterThan(0);
    expect((await call("PATCH", `/complaints/${id}/submission`, { status: "company_responded", company_response: "They offered a replacement." })).status).toBe(200);
    expect((await call("GET", `/complaints/${id}/tracker`)).json.stage).toBe("company_responded");
    const fu = tr.follow_ups[0];
    expect((await call("PATCH", `/complaints/${id}/follow-ups/${fu.id}`, { completed: true })).json.completed).toBe(true);

    const dash = (await call("GET", "/dashboard/summary")).json;
    expect(dash.total_complaints).toBe(1);
    expect(dash.recent_activity.length).toBeGreaterThan(0);
    const tl = (await call("GET", `/complaints/${id}/timeline`)).json;
    expect(tl.map((e: any) => e.event_type)).toContain("draft_approved");

    const reset = await call("POST", "/demo/reset", { scenario: "refund_not_received" });
    expect(reset.status).toBe(200);
    expect((await call("GET", "/complaints")).json.total).toBe(1);
    expect((await call("GET", `/complaints/${id}`)).status).toBe(404);
  });

  it("shows evidence inconsistencies, retries and the recorded recommendation for each scenario", async () => {
    const expected: Record<string, string> = {
      damaged_ecommerce_product: "nch", refund_not_received: "nch", defective_electronic_product: "nch", service_not_delivered: "nch", misleading_advertisement: "company_support",
    };
    for (const key of Object.keys(expected)) {
      _forget(); clearDemoData();
      const id = await startSample(key);
      await call("POST", `/complaints/${id}/investigate`);
      tick(60_000);
      const inv = (await call("GET", `/complaints/${id}/investigation`)).json;
      expect(inv.workflow_status, key).toBe("awaiting_approval");
      expect(inv.eligibility_result.recommended_channel, key).toBe(expected[key]);
      expect(inv.policy_result.is_simulated, key).toBe(true);
      expect(inv.rights_result.findings.every((f: any) => f.verification_status !== "verified_source"), key).toBe(true);
      if (key === "refund_not_received" || key === "misleading_advertisement") expect(inv.evidence_result.inconsistencies.length, key).toBeGreaterThan(0);
      const policy = inv.executions.find((e: any) => e.agent_name === "policy");
      expect(policy.attempt, key).toBe(key === "service_not_delivered" ? 2 : 1);
      const ev = (await call("GET", `/complaints/${id}/investigation/events`)).json.events;
      expect(ev.some((e: any) => e.event_type === "agent_retry"), key).toBe(key === "service_not_delivered");
      expect((await call("GET", `/complaints/${id}/draft`)).json.content.length, key).toBeGreaterThan(200);
    }
  });

  it("personalises the nearest scenario with the visitor's own entries and validates the form", async () => {
    await call("POST", "/demo/session", {});
    const bad = await call("POST", "/complaints", { title: "x", description: "short", company_name: "" });
    expect(bad.status).toBe(422);
    expect(bad.json.error.details.map((d: any) => d.field).sort()).toEqual(["company_name", "description", "title"]);
    const made = await call("POST", "/complaints", {
      title: "Blender stopped working", description: "My blender motor burnt out after two weeks of normal use and the shop will not exchange it.",
      company_name: "Zeta Home Appliances", product_or_service: "Mixer blender", order_reference: "ZH-7781", category: "defective_product",
      transaction_amount: 2750, transaction_date: "2026-12-01", desired_resolution: "Replacement or refund of Rs 2,750",
    });
    expect(made.status).toBe(201);
    const id = made.json.id;
    // attach the bundled sample evidence by uploading exactly its text, plus an unrelated file that is not read
    const f = new FormData();
    f.set("file", new File(["not a sample"], "photo.png", { type: "image/png" })); f.set("category", "screenshot");
    const up = await call("POST", `/complaints/${id}/evidence`, undefined, f);
    expect(up.status).toBe(201);
    expect(up.json.extraction_status).toBe("unsupported");
    const exe = new FormData(); exe.set("file", new File(["MZ"], "run.exe")); exe.set("category", "other");
    expect((await call("POST", `/complaints/${id}/evidence`, undefined, exe)).status).toBe(415);
    const big = new FormData(); big.set("file", new File([new Uint8Array(1100 * 1024)], "big.pdf")); big.set("category", "other");
    expect((await call("POST", `/complaints/${id}/evidence`, undefined, big)).status).toBe(413);

    await call("POST", `/complaints/${id}/investigate`);
    tick(60_000);
    const inv = (await call("GET", `/complaints/${id}/investigation`)).json;
    expect(inv.intake_result.company).toBe("Zeta Home Appliances");
    expect(JSON.stringify(inv.intake_result)).toContain("Mixer blender");
    expect(inv.evidence_result.documents).toHaveLength(1);
    expect(inv.evidence_result.documents[0].text_available).toBe(false);
    expect(inv.evidence_result.overall_strength).toBe("low");
    const draft = (await call("GET", `/complaints/${id}/draft`)).json;
    expect(draft.content).toContain("Zeta Home Appliances");
    expect(draft.content).toContain("2,750");
    expect(draft.content).not.toMatch(/Acme|KartNest|PulseTech/);
  });

  it("keeps progress across a reload (state is in localStorage) and can be cleared", async () => {
    const id = await startSample("service_not_delivered");
    await call("POST", `/complaints/${id}/investigate`);
    tick(60_000);
    _forget();
    expect((await call("GET", `/complaints/${id}/investigation`)).json.workflow_status).toBe("awaiting_approval");
    clearDemoData();
    expect(localStorage.getItem("resolveai.demo.v1")).toBeNull();
  });

  it("cancels and resumes an investigation, and serves downloads without a network", async () => {
    const id = await startSample("refund_not_received");
    const ev = (await call("GET", `/complaints/${id}/evidence`)).json[0];
    const dl = await demoFetch(new URL(`http://demo.test/api/v1/evidence/${ev.id}/download`), {});
    expect(dl.status).toBe(200);
    expect(await dl.text()).toContain("QuickBazaar");
    await call("POST", `/complaints/${id}/investigate`);
    tick(2000);
    expect((await call("POST", `/complaints/${id}/investigation/cancel`)).json.workflow_status).toBe("cancelled");
    tick(60_000);
    expect((await call("GET", `/complaints/${id}/investigation`)).json.workflow_status).toBe("cancelled");
    expect((await call("POST", `/complaints/${id}/investigation/resume`)).status).toBe(202);
    tick(60_000);
    expect((await call("GET", `/complaints/${id}/investigation`)).json.workflow_status).toBe("awaiting_approval");
  });
});
