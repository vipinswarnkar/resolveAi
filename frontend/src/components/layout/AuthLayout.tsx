import { ShieldCheck } from "lucide-react";
import type { ReactNode } from "react";
import { Logo } from "./Logo";

export function AuthLayout({ title, subtitle, children, footer }: { title: string; subtitle?: string; children: ReactNode; footer?: ReactNode }) {
  return (
    <div className="grid min-h-screen lg:grid-cols-[1fr_minmax(420px,520px)]">
      <aside className="relative hidden flex-col justify-between bg-ink-950 p-10 text-white lg:flex">
        <Logo light />
        <div className="max-w-md space-y-5">
          <h2 className="text-3xl font-semibold leading-tight text-white">Prepare a complaint you can stand behind.</h2>
          <p className="text-sm leading-relaxed text-ink-300">
            ResolveAI organises your documents, checks them against company policies, and drafts a complaint in which every
            amount, date and reference traces back to your own records.
          </p>
          <p className="flex items-start gap-2 text-xs text-ink-300">
            <ShieldCheck className="mt-0.5 size-4 shrink-0 text-accent-200" aria-hidden />
            Nothing is submitted on your behalf. You review and approve every step.
          </p>
        </div>
        <p className="text-xs text-ink-400">General information, not legal advice.</p>
      </aside>
      <main className="flex flex-col justify-center px-6 py-10 sm:px-12">
        <div className="mx-auto w-full max-w-sm">
          <div className="mb-8 lg:hidden"><Logo /></div>
          <h1 className="text-2xl font-semibold">{title}</h1>
          {subtitle && <p className="mt-1.5 text-sm text-ink-600">{subtitle}</p>}
          <div className="mt-6">{children}</div>
          {footer && <div className="mt-6 text-sm text-ink-600">{footer}</div>}
        </div>
      </main>
    </div>
  );
}
