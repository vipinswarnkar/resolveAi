import { ArrowLeft, Activity } from "lucide-react";
import { Link, Outlet } from "react-router-dom";
import { useAuth } from "@/auth/AuthContext";

/** Deliberately visually distinct from the user app: a dark top bar, no user navigation, no complaint content. */
export function AdminShell() {
  const { user } = useAuth();
  return (
    <div className="min-h-screen bg-surface-2">
      <header className="bg-ink-950 text-white">
        <div className="mx-auto flex h-14 max-w-6xl items-center justify-between px-4">
          <div className="flex items-center gap-2 text-sm font-semibold"><Activity className="size-4" aria-hidden /> ResolveAI operations</div>
          <div className="flex items-center gap-4 text-xs text-white/70">
            <span>{user?.email}</span>
            <Link to="/dashboard" className="inline-flex items-center gap-1 hover:text-white"><ArrowLeft className="size-3" aria-hidden /> Back to app</Link>
          </div>
        </div>
      </header>
      <main className="mx-auto max-w-6xl px-4 py-6"><Outlet /></main>
    </div>
  );
}
