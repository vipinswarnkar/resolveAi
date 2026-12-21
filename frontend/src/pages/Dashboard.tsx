import { AlarmClock, CheckCircle2, FilePlus2, FileSearch, FolderOpen, Hourglass, Inbox, Scale } from "lucide-react";
import type { ElementType } from "react";
import { Link } from "react-router-dom";
import { useDashboard } from "@/api/hooks";
import { useAuth } from "@/auth/AuthContext";
import { StatusChart } from "@/components/domain/StatusChart";
import { PageHeader } from "@/components/layout/PageHeader";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from "@/components/ui/card";
import { Alert, EmptyState, Skeleton } from "@/components/ui/feedback";
import { formatDateTime, titleCase } from "@/lib/utils";

function Stat({ icon: Icon, label, value, to, tone = "text-accent-600 bg-accent-50" }: { icon: ElementType; label: string; value: number; to?: string; tone?: string }) {
  const body = (
    <Card className="flex items-center gap-4 p-4 transition-colors hover:border-line-strong">
      <span className={`grid size-10 shrink-0 place-items-center rounded-lg ${tone}`}><Icon className="size-5" aria-hidden /></span>
      <div>
        <p className="text-2xl font-semibold tabular-nums text-ink-950">{value}</p>
        <p className="text-xs text-ink-500">{label}</p>
      </div>
    </Card>
  );
  return to ? <Link to={to} className="block rounded-card">{body}</Link> : body;
}

export function DashboardPage() {
  const { user } = useAuth();
  const { data, isPending, error } = useDashboard();

  return (
    <>
      <PageHeader
        title={`Welcome${user ? `, ${user.name.split(" ")[0]}` : ""}`}
        description="Where your complaints stand and what needs your attention."
        actions={<Button asChild><Link to="/complaints/new"><FilePlus2 />New complaint</Link></Button>}
      />
      {error && <Alert tone="error" title="Could not load your dashboard">{error.message}</Alert>}
      {isPending && <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">{Array.from({ length: 6 }).map((_, i) => <Skeleton key={i} className="h-20" />)}</div>}

      {data && data.total_complaints === 0 && (
        <Card>
          <EmptyState
            icon={Inbox}
            title="No complaints yet"
            description="Describe what happened and upload your documents. The agents will investigate and prepare a draft for your review."
            action={<Button asChild><Link to="/complaints/new"><FilePlus2 />Start your first complaint</Link></Button>}
          />
        </Card>
      )}

      {data && data.total_complaints > 0 && (
        <div className="space-y-6">
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            <Stat icon={Scale} label="Total complaints" value={data.total_complaints} to="/complaints" />
            <Stat icon={FileSearch} label="Active" value={data.active_complaints} to="/complaints?status=investigating" />
            <Stat icon={Hourglass} label="Awaiting your approval" value={data.awaiting_approval} to="/complaints?status=awaiting_approval" tone="text-warn-600 bg-warn-50" />
            <Stat icon={CheckCircle2} label="Resolved" value={data.resolved_complaints} to="/complaints?status=resolved" tone="text-ok-600 bg-ok-50" />
            <Stat icon={FolderOpen} label="Pending follow-ups" value={data.pending_follow_ups} to="/tracker" />
            <Stat icon={AlarmClock} label="Overdue follow-ups" value={data.overdue_follow_ups} to="/tracker" tone={data.overdue_follow_ups ? "text-bad-600 bg-bad-50" : "text-ink-500 bg-surface-2"} />
          </div>

          <div className="grid items-start gap-6 lg:grid-cols-2">
            <Card>
              <CardHeader><div><CardTitle>Complaints by status</CardTitle><CardDescription>Number of complaints in each stage.</CardDescription></div></CardHeader>
              <CardContent><StatusChart data={data.status_distribution} /></CardContent>
            </Card>
            <Card>
              <CardHeader><div><CardTitle>Recent activity</CardTitle><CardDescription>The latest events across your complaints.</CardDescription></div></CardHeader>
              <CardContent className="px-0 py-0">
                {data.recent_activity.length === 0 ? (
                  <p className="px-5 py-8 text-center text-sm text-ink-500">No activity yet.</p>
                ) : (
                  <ul className="divide-y divide-line">
                    {data.recent_activity.map((a, i) => (
                      <li key={`${a.complaint_id}-${i}`}>
                        <Link to={`/complaints/${a.complaint_id}`} className="block px-5 py-3 hover:bg-surface">
                          <p className="text-sm text-ink-900">{a.description}</p>
                          <p className="mt-0.5 text-xs text-ink-500">{a.complaint_title} · {titleCase(a.event_type)} · {formatDateTime(a.created_at)}</p>
                        </Link>
                      </li>
                    ))}
                  </ul>
                )}
              </CardContent>
            </Card>
          </div>
        </div>
      )}
    </>
  );
}
