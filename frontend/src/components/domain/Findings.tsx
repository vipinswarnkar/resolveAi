import { ExternalLink } from "lucide-react";
import type { ReactNode } from "react";
import {
  CHANNEL_LABELS, asResult, type EligibilityResult, type EvidenceResult, type IntakeResult, type Investigation,
  type PolicyResult, type RightsResult, type SourceRef,
} from "@/api/types";
import { Alert } from "@/components/ui/feedback";
import { Badge } from "@/components/ui/badge";
import { formatDate, formatINR, titleCase } from "@/lib/utils";
import { VerificationBadge } from "./badges";

function Section({ title, badge, children }: { title: string; badge?: ReactNode; children: ReactNode }) {
  return (
    <section className="space-y-3">
      <div className="flex flex-wrap items-center gap-2"><h3 className="text-sm font-semibold text-ink-950">{title}</h3>{badge}</div>
      {children}
    </section>
  );
}

function Bullets({ items }: { items: string[] }) {
  if (!items.length) return null;
  return <ul className="list-disc space-y-1 pl-5 text-sm text-ink-700">{items.map((t, i) => <li key={i}>{t}</li>)}</ul>;
}

function SourceLink({ s }: { s: SourceRef }) {
  return (
    <span className="inline-flex flex-wrap items-center gap-2 text-xs text-ink-500">
      {s.url ? <a className="inline-flex items-center gap-1 text-accent-600 hover:underline" href={s.url} target="_blank" rel="noopener noreferrer">{s.title}<ExternalLink className="size-3" aria-hidden /></a> : <span>{s.title}</span>}
      <VerificationBadge status={s.verification_status} />
    </span>
  );
}

export function IntakeFindings({ data }: { data: IntakeResult }) {
  return (
    <Section title="Complaint profile" badge={<VerificationBadge status={data.verification_status} />}>
      <p className="text-sm leading-relaxed text-ink-800">{data.summary}</p>
      <dl className="grid gap-3 text-sm sm:grid-cols-3">
        {[["Company", data.company], ["Category", titleCase(data.category)], ["Product or service", data.product_or_service],
          ["Order reference", data.order_reference], ["Amount", data.amount != null ? formatINR(data.amount) : null], ["Transaction date", data.transaction_date ? formatDate(data.transaction_date) : null]]
          .map(([k, v]) => <div key={k as string}><dt className="text-xs text-ink-500">{k}</dt><dd className="font-medium">{v || <span className="font-normal text-ink-400">Not provided</span>}</dd></div>)}
      </dl>
      {data.chronology.length > 0 && (<div><p className="mb-1 text-xs font-medium text-ink-500">Chronology</p><Bullets items={data.chronology} /></div>)}
    </Section>
  );
}

const STRENGTH: Record<string, "neutral" | "danger" | "warn" | "success"> = { none: "neutral", low: "danger", medium: "warn", high: "success" };

export function EvidenceFindings({ data }: { data: EvidenceResult }) {
  return (
    <Section title="Evidence analysis" badge={<VerificationBadge status={data.verification_status} />}>
      <div className="flex flex-wrap items-center gap-2 text-sm text-ink-700">
        <Badge tone={STRENGTH[data.overall_strength]}>Evidence strength: {data.overall_strength}</Badge><span>{data.summary}</span>
      </div>
      {data.documents.length > 0 && (
        <ul className="divide-y divide-line rounded-md border border-line">
          {data.documents.map((d) => (
            <li key={d.evidence_id} className="space-y-1 px-4 py-3 text-sm">
              <p className="font-medium">{d.filename} <span className="font-normal text-ink-500">· {titleCase(d.doc_type)}</span></p>
              {!d.text_available ? <p className="text-xs text-warn-600">No readable text could be extracted from this file.</p> : (
                <p className="text-xs text-ink-600">
                  {[d.amounts.length ? `Amounts: ${d.amounts.map((a) => formatINR(a)).join(", ")}` : "", d.dates.length ? `Dates: ${d.dates.map(formatDate).join(", ")}` : "", d.order_ids.length ? `References: ${d.order_ids.join(", ")}` : ""].filter(Boolean).join("  ·  ") || "No amounts, dates or references found."}
                </p>
              )}
              {d.simulated_extraction && <VerificationBadge status="simulated" />}
            </li>
          ))}
        </ul>
      )}
      {data.links.length > 0 && (<div><p className="mb-1 text-xs font-medium text-ink-500">What your documents support</p><Bullets items={data.links.map((l) => `${l.claim} (${l.filename})`)} /></div>)}
      {data.inconsistencies.length > 0 && (
        <div className="space-y-2">
          <p className="text-xs font-medium text-ink-500">Points to check</p>
          {data.inconsistencies.map((x, i) => <Alert key={i} tone={x.severity === "info" ? "info" : "warn"}>{x.description}</Alert>)}
        </div>
      )}
      {data.missing_evidence.length > 0 && (<div><p className="mb-1 text-xs font-medium text-ink-500">Evidence that would strengthen the complaint</p><Bullets items={data.missing_evidence} /></div>)}
    </Section>
  );
}

export function PolicyFindings({ data }: { data: PolicyResult }) {
  return (
    <Section title="Company policy research" badge={<VerificationBadge status={data.is_simulated ? "simulated" : data.verification_status} />}>
      {data.is_simulated && <Alert tone="sim">These policy pages are demo content from the mock search provider, not the company's real policy.</Alert>}
      {data.findings.length === 0 && <p className="text-sm text-ink-500">No policy documents were found for this company.</p>}
      {data.findings.map((f, i) => (
        <div key={i} className="space-y-2 rounded-md border border-line p-4">
          <div className="flex flex-wrap items-center justify-between gap-2"><p className="text-sm font-medium">{titleCase(f.policy_type)} policy</p><span className="text-xs text-ink-500">Confidence {Math.round(f.confidence * 100)}%</span></div>
          <blockquote className="border-l-2 border-accent-200 pl-3 text-sm italic text-ink-700">{f.clause_excerpt}</blockquote>
          <p className="text-xs text-ink-500">Excerpt copied from the retrieved source text.</p>
          <SourceLink s={f.source} />
          {f.notes.length > 0 && <Bullets items={f.notes} />}
        </div>
      ))}
      {data.conflicts_or_outdated.length > 0 && <Alert tone="warn" title="Conflicts or possibly outdated">{data.conflicts_or_outdated.join(" ")}</Alert>}
    </Section>
  );
}

export function RightsFindings({ data }: { data: RightsResult }) {
  return (
    <Section title="Consumer rights that may be relevant" badge={<VerificationBadge status={data.verification_status} />}>
      <Alert tone="warn" title="Pointers, not legal advice">{data.disclaimer}</Alert>
      {data.findings.map((f) => (
        <div key={f.kb_id} className="space-y-2 rounded-md border border-line p-4">
          <p className="text-sm font-medium">{f.provision}</p>
          <p className="text-sm text-ink-700">{f.why_it_may_apply}</p>
          <p className="text-xs text-ink-500">{f.limitations}</p>
          <SourceLink s={f.source} />
        </div>
      ))}
      {data.uncertainties.length > 0 && <Bullets items={data.uncertainties} />}
    </Section>
  );
}

export function EligibilityFindings({ data }: { data: EligibilityResult }) {
  return (
    <Section title="Recommended route" badge={<VerificationBadge status={data.verification_status} />}>
      <div className="rounded-md border border-accent-200 bg-accent-50 p-4">
        <p className="text-xs text-accent-700">Start with</p>
        <p className="text-base font-semibold text-ink-950">{CHANNEL_LABELS[data.recommended_channel] ?? data.recommended_channel}</p>
        <p className="mt-2 text-sm text-ink-700">{data.explanation}</p>
        <p className="mt-2 text-xs text-ink-500">The channel was chosen by fixed rules ({titleCase(data.decided_by)}); the model only explains it.</p>
      </div>
      <Bullets items={data.rationale_points} />
      {data.prerequisites.length > 0 && (
        <div>
          <p className="mb-1 text-xs font-medium text-ink-500">Prerequisites</p>
          <ul className="space-y-1 text-sm">{data.prerequisites.map((p, i) => <li key={i} className="flex gap-2"><Badge tone={p.met ? "success" : "warn"}>{p.met ? "Met" : "Not yet"}</Badge><span><span className="font-medium">{p.label}.</span> <span className="text-ink-600">{p.note}</span></span></li>)}</ul>
        </div>
      )}
      {data.deadlines.map((d, i) => (
        <Alert key={i} tone="warn" title={`${d.label}${d.date ? `: ${formatDate(d.date)}` : ""}`}>{d.note} Confirm any deadline independently.</Alert>
      ))}
      <p className="text-sm text-ink-700">{data.forum_note}</p>
      {data.next_steps.length > 0 && (<div><p className="mb-1 text-xs font-medium text-ink-500">Next steps</p><Bullets items={data.next_steps} /></div>)}
    </Section>
  );
}

export function useResults(inv: Investigation | null | undefined) {
  return {
    intake: asResult<IntakeResult>(inv?.intake_result),
    evidence: asResult<EvidenceResult>(inv?.evidence_result),
    policy: asResult<PolicyResult>(inv?.policy_result),
    rights: asResult<RightsResult>(inv?.rights_result),
    eligibility: asResult<EligibilityResult>(inv?.eligibility_result),
  };
}
