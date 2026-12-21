import { Link } from "react-router-dom";
import { cn } from "@/lib/utils";

export function Logo({ className, to = "/", light = false }: { className?: string; to?: string; light?: boolean }) {
  return (
    <Link to={to} className={cn("flex items-center gap-2.5 font-semibold tracking-tight", light ? "text-white" : "text-ink-950", className)} aria-label="ResolveAI home">
      <svg viewBox="0 0 32 32" className="size-7" aria-hidden>
        <rect width="32" height="32" rx="7" fill={light ? "#2f58b8" : "#12294d"} />
        <path d="M9 16.5l4.6 4.6L23 11.5" fill="none" stroke={light ? "#fff" : "#7fa6f5"} strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
      <span className="text-[17px]">ResolveAI</span>
    </Link>
  );
}
