import { AlertCircle, AlertTriangle, CheckCircle2, Info, Loader2 } from "lucide-react";
import * as React from "react";
import { cn } from "@/lib/utils";

type Tone = "info" | "warn" | "error" | "success" | "sim";
const tones: Record<Tone, { box: string; icon: React.ElementType }> = {
  info: { box: "border-accent-200 bg-accent-50 text-ink-800", icon: Info },
  warn: { box: "border-[#ecd29a] bg-warn-50 text-[#5c3b04]", icon: AlertTriangle },
  error: { box: "border-[#f0bdb9] bg-bad-50 text-[#7a1913]", icon: AlertCircle },
  success: { box: "border-[#b5dcc6] bg-ok-50 text-[#14522f]", icon: CheckCircle2 },
  sim: { box: "border-[#d4cbef] bg-sim-50 text-[#3d2a80]", icon: Info },
};

export function Alert({ tone = "info", title, children, className }: { tone?: Tone; title?: string; children?: React.ReactNode; className?: string }) {
  const { box, icon: Icon } = tones[tone];
  return (
    <div role={tone === "error" ? "alert" : "status"} className={cn("flex gap-3 rounded-md border px-4 py-3 text-sm", box, className)}>
      <Icon className="mt-0.5 size-4 shrink-0" aria-hidden />
      <div className="min-w-0 space-y-1">
        {title && <p className="font-semibold">{title}</p>}
        {children && <div className="leading-relaxed">{children}</div>}
      </div>
    </div>
  );
}

export function Spinner({ label = "Loading", className }: { label?: string; className?: string }) {
  return (
    <div role="status" className={cn("flex items-center gap-2 text-sm text-ink-500", className)}>
      <Loader2 className="size-4 animate-spin" aria-hidden />
      <span>{label}</span>
    </div>
  );
}

export function Skeleton({ className }: { className?: string }) {
  return <div aria-hidden className={cn("animate-pulse rounded-md bg-surface-2", className)} />;
}

export function EmptyState({ icon: Icon, title, description, action }: { icon: React.ElementType; title: string; description?: string; action?: React.ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center gap-3 px-6 py-14 text-center">
      <div className="flex size-11 items-center justify-center rounded-full bg-accent-50 text-accent-600"><Icon className="size-5" aria-hidden /></div>
      <div className="space-y-1">
        <p className="text-sm font-semibold text-ink-950">{title}</p>
        {description && <p className="mx-auto max-w-sm text-sm text-ink-500">{description}</p>}
      </div>
      {action}
    </div>
  );
}
