import type { J, Sub } from "./types";

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];

/** The same date in the three formats the recorded fixtures use: 2026-12-06, 06/12/2026, 06 December 2026. */
export function dateForms(iso: string | null | undefined): string[] {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso ?? "");
  if (!m) return [];
  const [, y, mo, d] = m;
  return [`${y}-${mo}-${d}`, `${d}/${mo}/${y}`, `${d} ${MONTHS[Number(mo) - 1]} ${y}`];
}

export function amountForms(n: number): string[] {
  const grouped = n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  return [grouped, grouped.replace(/\.00$/, ""), n.toFixed(2), String(Math.trunc(n))];
}

/**
 * Text replacements that turn the recorded scenario into the visitor's own complaint: company, product, order reference,
 * amount, dates and the visitor's wording. Longest strings first so a sentence is replaced before the words inside it.
 */
export function makeSubs(from: J, to: J): { subs: Sub[]; amountFrom: number | null; amountTo: number | null } {
  const subs: Sub[] = [];
  const add = (a: unknown, b: unknown) => {
    if (typeof a === "string" && typeof b === "string" && a.trim() && b.trim() && a !== b) subs.push({ from: a, to: b });
  };
  for (const k of ["description", "desired_resolution", "prior_contact_summary", "title", "company_name", "product_or_service", "order_reference"]) add(from[k], to[k]);
  const fa = dateForms(from.transaction_date), ta = dateForms(to.transaction_date);
  fa.forEach((f, i) => add(f, ta[i]));
  const fc = dateForms(from.prior_contact_date), tc = dateForms(to.prior_contact_date);
  fc.forEach((f, i) => add(f, tc[i]));
  const amountFrom = from.transaction_amount != null && from.transaction_amount !== "" ? Number(from.transaction_amount) : null;
  const amountTo = to.transaction_amount != null && to.transaction_amount !== "" ? Number(to.transaction_amount) : null;
  if (amountFrom != null && amountTo != null && amountFrom !== amountTo && Number.isFinite(amountFrom) && Number.isFinite(amountTo)) {
    const f = amountForms(amountFrom), t = amountForms(amountTo);
    f.forEach((x, i) => add(x, t[i]));
  }
  return { subs: subs.sort((a, b) => b.from.length - a.from.length), amountFrom, amountTo };
}

/** Apply the replacements to every string (and the one numeric amount) in a JSON value, without touching keys. */
export function personalize<T>(value: T, subs: Sub[], amountFrom: number | null, amountTo: number | null): T {
  if (!subs.length && (amountFrom == null || amountTo == null)) return value;
  const walk = (v: unknown): unknown => {
    if (typeof v === "string") { let s = v; for (const r of subs) if (s.includes(r.from)) s = s.split(r.from).join(r.to); return s; }
    if (typeof v === "number") return amountFrom != null && amountTo != null && v === amountFrom ? amountTo : v;
    if (Array.isArray(v)) return v.map(walk);
    if (v && typeof v === "object") return Object.fromEntries(Object.entries(v).map(([k, x]) => [k, walk(x)]));
    return v;
  };
  return walk(value) as T;
}

/** Which recorded scenario is closest to what the visitor typed. Used only when they enter their own complaint. */
export function pickScenario(category: string, text: string): string {
  const t = text.toLowerCase();
  if (/(advert|misleading|free installation|offer|discount|claimed|promised.*free)/.test(t) && !/(refund)/.test(t)) return "misleading_advertisement";
  if (category === "defective_product" || category === "warranty_rejected") {
    return /(phone|watch|laptop|battery|charger|tv|television|headphone|earbud|speaker|camera|tablet|electronic|appliance|motherboard|screen)/.test(t) || category === "warranty_rejected"
      ? "defective_electronic_product" : "damaged_ecommerce_product";
  }
  if (category === "delayed_delivery") return "damaged_ecommerce_product";
  if (category === "refund_denied" || category === "return_refused" || category === "unfair_cancellation") return "refund_not_received";
  if (["service_not_delivered", "subscription_dispute", "incorrect_billing", "unresponsive_support"].includes(category)) return "service_not_delivered";
  return "misleading_advertisement";
}
