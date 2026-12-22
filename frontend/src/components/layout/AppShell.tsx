import {
  FilePlus2, FolderLock, LayoutDashboard, ListChecks, LogOut, Menu, Route, Scale, Settings, X, FlaskConical, Activity,
} from "lucide-react";
import { useState } from "react";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import { useHealth } from "@/api/hooks";
import { useAuth } from "@/auth/AuthContext";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { DemoBanner } from "./DemoBanner";
import { Logo } from "./Logo";

const NAV = [
  { to: "/dashboard", label: "Dashboard", icon: LayoutDashboard },
  { to: "/complaints/new", label: "New complaint", icon: FilePlus2 },
  { to: "/complaints", label: "My complaints", icon: Scale, end: true },
  { to: "/evidence", label: "Evidence vault", icon: FolderLock },
  { to: "/tracker", label: "Resolution tracker", icon: Route },
  { to: "/settings", label: "Settings", icon: Settings },
];

export function AppShell() {
  const { user, logout } = useAuth();
  const nav = useNavigate();
  const loc = useLocation();
  const [open, setOpen] = useState(false);
  const health = useHealth();

  const sidebar = (
    <nav aria-label="Primary" className="flex h-full flex-col">
      <div className="flex h-16 items-center px-5"><Logo to="/dashboard" /></div>
      <ul className="flex-1 space-y-0.5 px-3 py-2">
        {NAV.filter((n) => !(user?.is_demo && n.to === "/settings")).map(({ to, label, icon: Icon, end }) => (
          <li key={to}>
            <NavLink
              to={to}
              end={end}
              onClick={() => setOpen(false)}
              className={({ isActive }) => cn(
                "flex items-center gap-3 rounded-md px-3 py-2 text-sm font-medium transition-colors",
                isActive ? "bg-accent-50 text-accent-700" : "text-ink-600 hover:bg-surface-2 hover:text-ink-900",
              )}
            >
              <Icon className="size-4" aria-hidden />{label}
            </NavLink>
          </li>
        ))}
      </ul>
      <div className="border-t border-line p-3">
        <div className="mb-2 flex items-center gap-3 px-2">
          <div className="grid size-8 place-items-center rounded-full bg-ink-900 text-xs font-semibold text-white" aria-hidden>
            {user?.name?.slice(0, 1).toUpperCase()}
          </div>
          <div className="min-w-0">
            <p className="truncate text-sm font-medium text-ink-900">{user?.name}</p>
            <p className="truncate text-xs text-ink-500">{user?.email}</p>
          </div>
        </div>
        {user?.is_admin && (
          <NavLink to="/admin" className="mb-1 flex items-center gap-2 rounded-md px-3 py-1.5 text-xs font-medium text-ink-500 hover:bg-surface-2 hover:text-ink-900">
            <Activity className="size-3.5" aria-hidden /> Operations
          </NavLink>
        )}
        <Button variant="ghost" size="sm" className="w-full justify-start" onClick={() => {
          logout();
          // A guest goes back to the public landing page. A full page load also guarantees nothing of the guest's session
          // is left in memory, and avoids the protected-route redirect to /login that a state change would trigger first.
          if (user?.is_demo) window.location.assign("/"); else nav("/login");
        }}>
          <LogOut /> {user?.is_demo ? "Leave demo" : "Sign out"}
        </Button>
      </div>
    </nav>
  );

  return (
    <div className="min-h-screen lg:grid lg:grid-cols-[250px_1fr]">
      <aside className="sticky top-0 hidden h-screen border-r border-line bg-white lg:block">{sidebar}</aside>

      {open && (
        <div className="fixed inset-0 z-40 lg:hidden" role="dialog" aria-modal="true" aria-label="Navigation">
          <button className="absolute inset-0 bg-ink-950/40" aria-label="Close navigation" onClick={() => setOpen(false)} />
          <aside className="absolute inset-y-0 left-0 w-64 bg-white shadow-pop">{sidebar}</aside>
        </div>
      )}

      <div className="min-w-0">
        <header className="sticky top-0 z-30 flex h-14 items-center gap-3 border-b border-line bg-white/90 px-4 backdrop-blur lg:hidden">
          <Button variant="ghost" size="icon" aria-label={open ? "Close menu" : "Open menu"} onClick={() => setOpen(!open)}>
            {open ? <X /> : <Menu />}
          </Button>
          <Logo to="/dashboard" />
        </header>

        <DemoBanner />
        {health.data?.mock_mode && !user?.is_demo && (
          <div className="flex items-center gap-2 border-b border-[#d4cbef] bg-sim-50 px-4 py-2 text-xs text-[#3d2a80] sm:px-8" role="status">
            <FlaskConical className="size-3.5 shrink-0" aria-hidden />
            <span>
              <strong>Mock mode.</strong> Policy research, document reading and portal guidance are simulated and labelled as such.
              Nothing is sent to a real company or government portal.
            </span>
          </div>
        )}

        <main key={loc.pathname} className="mx-auto w-full max-w-6xl px-4 py-6 sm:px-8 sm:py-8">
          <Outlet />
        </main>
        <footer className="mx-auto max-w-6xl px-4 pb-8 text-xs text-ink-500 sm:px-8">
          <ListChecks className="mr-1.5 inline size-3.5 align-text-bottom" aria-hidden />
          ResolveAI prepares information to help you act. It is not legal advice, and you decide what is submitted.
        </footer>
      </div>
    </div>
  );
}
