import { Compass, FlaskConical, RotateCcw } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { ApiError } from "@/api/client";
import { useResetDemo } from "@/api/demo";
import { useAuth } from "@/auth/AuthContext";
import { Button } from "@/components/ui/button";
import { DEMO_FRONTEND } from "@/demo/flag";

/** "5 h 12 min" / "42 min" until the guest's data is deleted. */
export function timeLeft(expires: string | null | undefined, now = Date.now()): string | null {
  if (!expires) return null;
  const mins = Math.floor((new Date(expires).getTime() - now) / 60000);
  if (!Number.isFinite(mins)) return null;
  if (mins <= 0) return "less than a minute";
  return mins >= 60 ? `${Math.floor(mins / 60)} h ${mins % 60} min` : `${mins} min`;
}

export function DemoBanner({ hideTour = false }: { hideTour?: boolean }) {
  const { user } = useAuth();
  const reset = useResetDemo();
  const nav = useNavigate();
  const [error, setError] = useState<string | null>(null);
  if (!user?.is_demo) return null;
  const left = timeLeft(user.demo_expires_at);

  async function doReset() {
    setError(null);
    if (!window.confirm(DEMO_FRONTEND ? "Clear everything saved in this browser for the demo and start again from a sample complaint?" : "Delete everything you created in this demo and start again from the sample complaint?")) return;
    try {
      const r = await reset.mutateAsync(undefined);
      nav(`/complaints/${r.complaint_id}`);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not reset the demo.");
    }
  }

  return (
    <div className="border-b border-[#d4cbef] bg-sim-50 px-4 py-2 text-xs text-[#3d2a80] sm:px-8" role="status">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
        <FlaskConical className="size-3.5 shrink-0" aria-hidden />
        <span className="min-w-0 flex-1">
          {DEMO_FRONTEND ? (
            <>
              <strong>DEMO MODE · runs entirely in your browser.</strong> There is no backend: the investigation is a simulation that replays
              output recorded from the real workflow's mock providers. Nothing is filed anywhere. Progress is saved in this browser only.
              Do not enter real personal information.
            </>
          ) : (
            <>
              <strong>Live demo (guest).</strong> The agents and the workflow are real; the AI, web search and portal guidance are
              simulated and labelled. Sample data only: do not enter real personal information.{left ? ` Your data is deleted in ${left}.` : ""}
            </>
          )}
        </span>
        {!hideTour && <Button asChild size="sm" variant="outline"><Link to="/demo"><Compass />Guided tour</Link></Button>}
        <Button size="sm" variant="outline" onClick={doReset} loading={reset.isPending}><RotateCcw />Reset demo data</Button>
      </div>
      {error && <p role="alert" className="mt-1 text-bad-600">{error}</p>}
    </div>
  );
}
