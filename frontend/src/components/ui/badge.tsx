import { cva, type VariantProps } from "class-variance-authority";
import * as React from "react";
import { cn } from "@/lib/utils";

const badge = cva("inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-xs font-medium leading-5", {
  variants: {
    tone: {
      neutral: "border-line bg-surface-2 text-ink-700",
      info: "border-accent-200 bg-accent-50 text-accent-700",
      success: "border-[#b5dcc6] bg-ok-50 text-ok-600",
      warn: "border-[#ecd29a] bg-warn-50 text-warn-600",
      danger: "border-[#f0bdb9] bg-bad-50 text-bad-600",
      sim: "border-[#d4cbef] bg-sim-50 text-sim-600",
    },
  },
  defaultVariants: { tone: "neutral" },
});

export function Badge({ className, tone, ...p }: React.HTMLAttributes<HTMLSpanElement> & VariantProps<typeof badge>) {
  return <span className={cn(badge({ tone }), className)} {...p} />;
}
