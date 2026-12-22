import { useState } from "react";
import { ADMIN_PAGE_SIZE, useAdminAudit, useAdminExecutions, useAdminMetrics, useAdminOverview, useAdminUsage } from "@/api/hooks";
import { PageHeader } from "@/components/layout/PageHeader";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Alert, Skeleton } from "@/components/ui/feedback";
import { Pagination } from "@/components/ui/pagination";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";

const fmtMs = (ms?: number | null) => (ms == null ? "-" : ms >= 1000 ? `${(ms / 1000).toFixed(1)} s` : `${ms} ms`);
const fmtUsd = (v?: number | null) => (v == null ? "n/a" : `$${v.toFixed(4)}`);
const when = (iso: string) => new Date(iso).toLocaleString();

function Table({ head, children, empty }: { head: string[]; children: React.ReactNode[]; empty: string }) {
  if (children.length === 0) return <p className="px-5 py-4 text-sm text-ink-500">{empty}</p>;
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-sm">
        <thead className="bg-surface-2 text-xs uppercase tracking-wide text-ink-500">
          <tr>{head.map((h) => <th key={h} scope="col" className="px-4 py-2 font-medium">{h}</th>)}</tr>
        </thead>
        <tbody className="divide-y divide-line">{children}</tbody>
      </table>
    </div>
  );
}
const Td = ({ children, mono }: { children: React.ReactNode; mono?: boolean }) => <td className={`px-4 py-2 ${mono ? "font-mono text-xs" : ""}`}>{children}</td>;

function Counts({ title, rows }: { title: string; rows: { label: string; count: number }[] }) {
  return (
    <Card>
      <CardHeader><CardTitle>{title}</CardTitle></CardHeader>
      <CardContent>
        {rows.length === 0 ? <p className="text-sm text-ink-500">None yet.</p> : (
          <dl className="space-y-1 text-sm">
            {rows.map((r) => <div key={r.label} className="flex justify-between"><dt className="text-ink-600">{r.label}</dt><dd className="tabular-nums font-medium">{r.count}</dd></div>)}
          </dl>
        )}
      </CardContent>
    </Card>
  );
}

export function AdminPage() {
  const [hours, setHours] = useState(24);
  const overview = useAdminOverview(true);
  const [execPage, setExecPage] = useState(1);
  const [auditPage, setAuditPage] = useState(1);
  const executions = useAdminExecutions(true, execPage);
  const usage = useAdminUsage(true, hours);
  const metrics = useAdminMetrics(true);
  const audit = useAdminAudit(true, auditPage);
  const o = overview.data;

  return (
    <>
      <PageHeader title="Monitoring" description="Runtime configuration, agent executions, provider usage and security events. Metadata only: no complaint or document content is shown here." />
      {overview.isError && <Alert tone="error" className="mb-4">Could not load monitoring data. You may not have administrator access.</Alert>}

      {o?.runtime.mock_mode && <Alert tone="warn" className="mb-4">Mock mode is on: every provider is simulated and no real calls, emails or costs occur.</Alert>}

      <Tabs defaultValue="overview">
        <TabsList>
          <TabsTrigger value="overview">Overview</TabsTrigger>
          <TabsTrigger value="executions">Executions</TabsTrigger>
          <TabsTrigger value="usage">Usage and cost</TabsTrigger>
          <TabsTrigger value="metrics">Live metrics</TabsTrigger>
          <TabsTrigger value="audit">Audit</TabsTrigger>
        </TabsList>

        <TabsContent value="overview" className="space-y-4">
          {!o ? <Skeleton className="h-40" /> : (
            <>
              <Card>
                <CardHeader><div><CardTitle>Runtime</CardTitle><CardDescription>Configuration summary. Secrets are never shown.</CardDescription></div></CardHeader>
                <CardContent>
                  <dl className="grid gap-x-8 gap-y-2 text-sm sm:grid-cols-2" data-testid="runtime">
                    {([
                      ["Environment", o.runtime.environment], ["Mock mode", o.runtime.mock_mode ? "on" : "off"],
                      ["Task runner", o.runtime.task_runner], ["Log format", o.runtime.log_format],
                      ["Malware scan", o.runtime.malware_scan], ["Refresh cookie", o.runtime.refresh_cookie ? "on" : "off"],
                      ["Tracing", o.runtime.tracing.enabled ? (o.runtime.tracing.content_hidden ? "on, content hidden" : "on, INCLUDES CONTENT") : `off (${o.runtime.tracing.reason ?? "disabled"})`],
                      ["Metrics since", when(o.runtime.started_at)],
                    ] as const).map(([k, v]) => <div key={k} className="flex justify-between gap-4"><dt className="text-ink-600">{k}</dt><dd className="font-medium">{v}</dd></div>)}
                  </dl>
                  <h4 className="mt-4 text-xs font-semibold uppercase tracking-wide text-ink-500">Providers</h4>
                  <dl className="mt-1 grid gap-x-8 gap-y-1 text-sm sm:grid-cols-2" data-testid="providers">
                    {Object.entries(o.runtime.providers).map(([k, v]) => <div key={k} className="flex justify-between gap-4"><dt className="text-ink-600">{k}</dt><dd className="font-medium">{v}</dd></div>)}
                  </dl>
                </CardContent>
              </Card>
              <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
                <Card><CardHeader><CardTitle>Users</CardTitle></CardHeader><CardContent className="text-sm"><p><span className="text-2xl font-semibold tabular-nums">{o.users_total}</span> accounts</p><p className="text-ink-500">{o.users_verified} with a confirmed email</p></CardContent></Card>
                <Counts title="Complaints by status" rows={o.complaints_by_status} />
                <Counts title="Investigations by status" rows={o.investigations_by_status} />
                <Counts title="Evidence processing" rows={o.evidence_by_status} />
                <Counts title="Emails, last 7 days" rows={o.emails_7d} />
                <Counts title="Audit events, last 24 h" rows={o.audit_24h} />
              </div>
            </>
          )}
        </TabsContent>

        <TabsContent value="executions">
          <Card>
            <CardHeader><div><CardTitle>Recent agent executions</CardTitle><CardDescription>Newest first. Durations are wall-clock; tokens and cost come from the provider and your configured prices.</CardDescription></div></CardHeader>
            <Table head={["Started", "Investigation", "Agent", "Status", "Try", "Duration", "LLM", "Tokens in/out", "Cost"]} empty="No executions yet.">
              {(executions.data?.items ?? []).map((e) => (
                <tr key={e.id} data-testid="execution-row">
                  <Td>{when(e.started_at)}</Td><Td mono>{e.investigation_id.slice(0, 8)}</Td><Td>{e.agent_name}</Td>
                  <Td><span className={e.status === "failed" ? "font-medium text-bad-600" : ""}>{e.status}{e.has_error ? " (error)" : ""}</span></Td>
                  <Td>{e.attempt}</Td><Td>{fmtMs(e.duration_ms)}</Td>
                  <Td>{e.llm_calls ? `${e.llm_provider ?? "?"}${e.llm_model ? ` / ${e.llm_model}` : ""} (${e.llm_calls} calls${e.llm_failed_calls ? `, ${e.llm_failed_calls} failed` : ""})` : "-"}</Td>
                  <Td>{e.llm_calls ? `${e.input_tokens} / ${e.output_tokens}` : "-"}</Td><Td>{e.llm_calls ? fmtUsd(e.cost_usd) : "-"}</Td>
                </tr>
              ))}
            </Table>
            <Pagination page={execPage} pageSize={ADMIN_PAGE_SIZE} total={executions.data?.total ?? 0} noun="executions" onPage={setExecPage} busy={executions.isFetching} />
          </Card>
        </TabsContent>

        <TabsContent value="usage">
          <Card>
            <CardHeader>
              <div><CardTitle>LLM usage by provider and model</CardTitle><CardDescription>Cost is an estimate from your configured per-million-token prices; "n/a" means no price is set.</CardDescription></div>
              <label className="text-xs text-ink-600">Window{" "}
                <select className="ml-1 rounded border border-line bg-white px-2 py-1" value={hours} onChange={(e) => setHours(Number(e.target.value))}>
                  <option value={24}>24 hours</option><option value={168}>7 days</option><option value={720}>30 days</option>
                </select>
              </label>
            </CardHeader>
            <Table head={["Provider", "Model", "Calls", "Failed", "Input tokens", "Output tokens", "Est. cost"]} empty="No LLM usage in this window.">
              {(usage.data?.rows ?? []).map((r) => (
                <tr key={`${r.provider}-${r.model}`} data-testid="usage-row">
                  <Td>{r.provider}</Td><Td>{r.model ?? "-"}</Td><Td>{r.calls}</Td><Td>{r.failed_calls}</Td><Td>{r.input_tokens}</Td><Td>{r.output_tokens}</Td>
                  <Td>{fmtUsd(r.cost_usd)}{r.cost_usd != null && !r.cost_complete ? " (partial)" : ""}</Td>
                </tr>
              ))}
            </Table>
          </Card>
        </TabsContent>

        <TabsContent value="metrics" className="space-y-4">
          {metrics.data && <Alert tone="info">{metrics.data.scope}</Alert>}
          <Card>
            <CardHeader><CardTitle>Provider calls</CardTitle></CardHeader>
            <Table head={["Kind", "Provider", "Task", "Outcome", "Calls", "Retries", "Avg", "p95*", "Max"]} empty="No provider calls in this process yet.">
              {(metrics.data?.provider_calls ?? []).map((m) => (
                <tr key={`${m.kind}${m.provider}${m.task}${m.outcome}`}><Td>{m.kind}</Td><Td>{m.provider}</Td><Td>{m.task}</Td><Td>{m.outcome}</Td><Td>{m.count}</Td><Td>{m.retries}</Td><Td>{fmtMs(m.avg_ms)}</Td><Td>{fmtMs(m.p95_ms)}</Td><Td>{fmtMs(m.max_ms)}</Td></tr>
              ))}
            </Table>
          </Card>
          <Card>
            <CardHeader><CardTitle>Agents</CardTitle></CardHeader>
            <Table head={["Agent", "Status", "Runs", "Avg", "p95*"]} empty="No agent runs in this process yet.">
              {(metrics.data?.agents ?? []).map((a) => <tr key={`${a.agent}${a.status}`}><Td>{a.agent}</Td><Td>{a.status}</Td><Td>{a.count}</Td><Td>{fmtMs(a.avg_ms)}</Td><Td>{fmtMs(a.p95_ms)}</Td></tr>)}
            </Table>
          </Card>
          <Card>
            <CardHeader><CardTitle>HTTP routes</CardTitle></CardHeader>
            <Table head={["Method", "Route", "Class", "Requests", "Avg", "p95*"]} empty="No requests recorded yet.">
              {(metrics.data?.http ?? []).map((h) => <tr key={`${h.method}${h.route}${h.status_class}`}><Td>{h.method}</Td><Td mono>{h.route}</Td><Td>{h.status_class}</Td><Td>{h.count}</Td><Td>{fmtMs(h.avg_ms)}</Td><Td>{fmtMs(h.p95_ms)}</Td></tr>)}
            </Table>
          </Card>
          <p className="text-xs text-ink-500">* p95 is the upper edge of the histogram bucket holding the 95th percentile, capped at the observed maximum: a coarse over-estimate, not an exact value.</p>
        </TabsContent>

        <TabsContent value="audit">
          <Card>
            <CardHeader><div><CardTitle>Recent audit events</CardTitle><CardDescription>Users appear as the first 8 characters of their id; addresses are truncated. Viewing this list is itself recorded.</CardDescription></div></CardHeader>
            <Table head={["When", "Event", "Outcome", "User", "Address", "Request"]} empty="No events.">
              {(audit.data?.items ?? []).map((a) => (
                <tr key={`${a.created_at}${a.request_id}${a.event}`} data-testid="audit-row"><Td>{when(a.created_at)}</Td><Td>{a.event}</Td><Td>{a.outcome}</Td><Td mono>{a.user ?? "-"}</Td><Td mono>{a.ip ?? "-"}</Td><Td mono>{a.request_id?.slice(0, 8) ?? "-"}</Td></tr>
              ))}
            </Table>
            <Pagination page={auditPage} pageSize={ADMIN_PAGE_SIZE} total={audit.data?.total ?? 0} noun="events" onPage={setAuditPage} busy={audit.isFetching} />
          </Card>
        </TabsContent>
      </Tabs>
    </>
  );
}
