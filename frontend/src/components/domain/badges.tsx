import { BadgeCheck, Bot, FlaskConical, ShieldQuestion, UserRound } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import type { VerificationStatus } from "@/api/types";
import { titleCase } from "@/lib/utils";

const V: Record<VerificationStatus, { label: string; tone: "success" | "info" | "warn" | "sim" | "neutral"; icon: React.ElementType; hint: string }> = {
  verified: { label: "Verified", tone: "success", icon: BadgeCheck, hint: "Checked against an authoritative source." },
  ai_generated: { label: "AI-generated", tone: "info", icon: Bot, hint: "Produced by an AI model from your inputs. Review before relying on it." },
  needs_verification: { label: "Needs verification", tone: "warn", icon: ShieldQuestion, hint: "A pointer to be confirmed against the official text or a legal professional." },
  simulated: { label: "Simulated", tone: "sim", icon: FlaskConical, hint: "Produced by the built-in mock providers. Not real data." },
  user_provided: { label: "Provided by you", tone: "neutral", icon: UserRound, hint: "Entered or uploaded by you." },
};

/** Distinguishes verified facts, AI output, items needing checks and simulated (mock) data. */
export function VerificationBadge({ status }: { status?: string | null }) {
  const v = V[(status as VerificationStatus) ?? "ai_generated"] ?? V.ai_generated;
  const Icon = v.icon;
  return (
    <Badge tone={v.tone} title={v.hint}>
      <Icon className="size-3" aria-hidden />
      {v.label}
    </Badge>
  );
}

export function SimulatedBadge() {
  return <VerificationBadge status="simulated" />;
}

const STATUS_TONE: Record<string, "neutral" | "info" | "warn" | "success" | "danger"> = {
  draft: "neutral", investigating: "info", needs_info: "warn", awaiting_approval: "warn", approved: "info",
  submitted: "info", escalated: "warn", resolved: "success", closed: "neutral",
  running: "info", pending: "neutral", completed: "success", failed: "danger", cancelled: "neutral",
  prepared: "neutral", acknowledged: "info", company_responded: "info", rejected: "danger",
};

export function StatusBadge({ status }: { status: string }) {
  return <Badge tone={STATUS_TONE[status] ?? "neutral"}>{titleCase(status)}</Badge>;
}
