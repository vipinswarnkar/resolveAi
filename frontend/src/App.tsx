import { Suspense, lazy } from "react";
import { Route, Routes } from "react-router-dom";
import { AdminRoute, ProtectedRoute, PublicOnlyRoute } from "@/auth/ProtectedRoute";
import { AdminShell } from "@/components/layout/AdminShell";
import { AppShell } from "@/components/layout/AppShell";
import { Spinner } from "@/components/ui/feedback";
import { ForgotPasswordPage, LoginPage, RegisterPage, ResetPasswordPage, VerifyEmailPage } from "@/pages/AuthPages";
import { DemoPage } from "@/pages/Demo";
import { LandingPage } from "@/pages/Landing";
import { NotFoundPage } from "@/pages/NotFound";

// Signed-in pages load on demand so the landing and sign-in pages stay small (charts are the heaviest part).
const named = <K extends string>(load: () => Promise<Record<K, React.ComponentType>>, key: K) =>
  lazy(() => load().then((m) => ({ default: m[key] })));

const AdminPage = named(() => import("@/pages/AdminPage"), "AdminPage");
const DashboardPage = named(() => import("@/pages/Dashboard"), "DashboardPage");
const ComplaintsPage = named(() => import("@/pages/Complaints"), "ComplaintsPage");
const NewComplaintPage = named(() => import("@/pages/NewComplaint"), "NewComplaintPage");
const ComplaintDetailPage = named(() => import("@/pages/ComplaintDetail"), "ComplaintDetailPage");
const InvestigationPage = named(() => import("@/pages/Investigation"), "InvestigationPage");
const BuilderPage = named(() => import("@/pages/Builder"), "BuilderPage");
const VaultPage = named(() => import("@/pages/Vault"), "VaultPage");
const TrackerPage = named(() => import("@/pages/Tracker"), "TrackerPage");
const SettingsPage = named(() => import("@/pages/Settings"), "SettingsPage");

export function App() {
  return (
    <Suspense fallback={<div className="grid min-h-screen place-items-center"><Spinner label="Loading" /></div>}>
      <Routes>
        <Route path="/" element={<LandingPage />} />
        <Route path="/demo" element={<DemoPage />} />
        <Route path="/reset-password" element={<ResetPasswordPage />} />
        <Route path="/verify-email" element={<VerifyEmailPage />} />
        <Route element={<PublicOnlyRoute />}>
          <Route path="/login" element={<LoginPage />} />
          <Route path="/register" element={<RegisterPage />} />
          <Route path="/forgot-password" element={<ForgotPasswordPage />} />
        </Route>
        <Route element={<ProtectedRoute />}>
          <Route element={<AdminRoute />}>
            <Route element={<AdminShell />}>
              <Route path="/admin" element={<AdminPage />} />
            </Route>
          </Route>
          <Route element={<AppShell />}>
            <Route path="/dashboard" element={<DashboardPage />} />
            <Route path="/complaints" element={<ComplaintsPage />} />
            <Route path="/complaints/new" element={<NewComplaintPage />} />
            <Route path="/complaints/:id" element={<ComplaintDetailPage />} />
            <Route path="/complaints/:id/investigation" element={<InvestigationPage />} />
            <Route path="/complaints/:id/builder" element={<BuilderPage />} />
            <Route path="/evidence" element={<VaultPage />} />
            <Route path="/tracker" element={<TrackerPage />} />
            <Route path="/settings" element={<SettingsPage />} />
          </Route>
        </Route>
        <Route path="*" element={<NotFoundPage />} />
      </Routes>
    </Suspense>
  );
}
