import { Navigate, Outlet, useLocation } from "react-router-dom";
import { Spinner } from "@/components/ui/feedback";
import { useAuth } from "./AuthContext";

export function ProtectedRoute() {
  const { user, loading } = useAuth();
  const location = useLocation();
  if (loading) return <div className="grid min-h-screen place-items-center"><Spinner label="Checking your session" /></div>;
  if (!user) return <Navigate to="/login" replace state={{ from: location.pathname + location.search }} />;
  return <Outlet />;
}

/** Login and register pages bounce signed-in users to the dashboard. */
export function PublicOnlyRoute() {
  const { user, loading } = useAuth();
  if (loading) return <div className="grid min-h-screen place-items-center"><Spinner label="Checking your session" /></div>;
  if (user) return <Navigate to="/dashboard" replace />;
  return <Outlet />;
}

/** Operator pages. The server enforces this too (403); this only keeps non-admins from landing on a dead page. */
export function AdminRoute() {
  const { user } = useAuth();
  if (!user?.is_admin) return <Navigate to="/dashboard" replace />;
  return <Outlet />;
}
