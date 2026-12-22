import { keepPreviousData, useMutation, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";
import { useCallback, useRef } from "react";
import { ApiError, api, apiPaged, health } from "./client";
import type {
  AdminAuditRow, AdminExecution, AdminMetrics, AdminOverview, AdminUsage, Approval, Complaint, ComplaintCreate, ComplaintEvent, ComplaintPage, ComplaintUpdate, Dashboard, Draft, Evidence,
  EvidenceDetail, EventsPage, FollowUp, Investigation, InvestigationEvent, Submission, Tracker, User, VaultItem,
} from "./types";

export const qk = {
  me: ["me"] as const,
  health: ["health"] as const,
  dashboard: ["dashboard"] as const,
  complaints: (p?: object) => ["complaints", p ?? {}] as const,
  complaint: (id: string) => ["complaint", id] as const,
  timeline: (id: string) => ["timeline", id] as const,
  evidence: (id: string) => ["evidence", id] as const,
  vault: ["vault"] as const,
  evidenceItem: (id: string) => ["evidence-item", id] as const,
  investigation: (id: string) => ["investigation", id] as const,
  events: (id: string) => ["events", id] as const,
  draft: (id: string) => ["draft", id] as const,
  drafts: (id: string) => ["drafts", id] as const,
  submission: (id: string) => ["submission", id] as const,
  tracker: (id: string) => ["tracker", id] as const,
  followUps: (id: string) => ["follow-ups", id] as const,
};

/** Everything that can change when the workflow moves or the user acts on a complaint. */
export function invalidateComplaint(qc: QueryClient, id: string, { except }: { except?: readonly unknown[] } = {}) {
  for (const key of [
    qk.complaint(id), qk.timeline(id), qk.investigation(id), qk.events(id), qk.draft(id), qk.drafts(id),
    qk.submission(id), qk.tracker(id), qk.followUps(id), qk.evidence(id), qk.vault, qk.dashboard, ["complaints"],
  ]) if (!except || JSON.stringify(key) !== JSON.stringify(except)) qc.invalidateQueries({ queryKey: key });
}

const notFoundAsNull = async <T,>(p: Promise<T>): Promise<T | null> => {
  try { return await p; } catch (e) {
    if (e instanceof ApiError && e.status === 404) return null;
    throw e;
  }
};

/* ------------------------------------------------------------------ app */
export const useHealth = () => useQuery({ queryKey: qk.health, queryFn: health, staleTime: 60_000, retry: false });

export const useMe = (enabled: boolean) =>
  useQuery({ queryKey: qk.me, queryFn: () => api<User>("/auth/me"), enabled, staleTime: 5 * 60_000, retry: false });

export const useDashboard = () => useQuery({ queryKey: qk.dashboard, queryFn: () => api<Dashboard>("/dashboard/summary") });

/* ------------------------------------------------------------ complaints */
export interface ComplaintFilters {
  q?: string; status?: string; category?: string; sort?: string; order?: "asc" | "desc"; page?: number; page_size?: number;
}
export const useComplaints = (filters: ComplaintFilters) =>
  useQuery({
    queryKey: qk.complaints(filters),
    queryFn: () => api<ComplaintPage>("/complaints", { query: { ...filters } }),
    placeholderData: keepPreviousData,
  });

export const useComplaint = (id: string) =>
  useQuery({ queryKey: qk.complaint(id), queryFn: () => api<Complaint>(`/complaints/${id}`), enabled: !!id });

export const useTimeline = (id: string) =>
  useQuery({ queryKey: qk.timeline(id), queryFn: () => api<ComplaintEvent[]>(`/complaints/${id}/timeline`), enabled: !!id });

export function useCreateComplaint() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: ComplaintCreate) => api<Complaint>("/complaints", { method: "POST", body }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["complaints"] }); qc.invalidateQueries({ queryKey: qk.dashboard }); },
  });
}

export function useUpdateComplaint(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: ComplaintUpdate) => api<Complaint>(`/complaints/${id}`, { method: "PATCH", body }),
    onSuccess: () => invalidateComplaint(qc, id),
  });
}

export function useDeleteComplaint() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api<void>(`/complaints/${id}`, { method: "DELETE" }),
    onSuccess: () => { qc.invalidateQueries(); },
  });
}

/* -------------------------------------------------------------- evidence */
export const useEvidence = (complaintId: string) =>
  useQuery({
    queryKey: qk.evidence(complaintId),
    queryFn: () => api<Evidence[]>(`/complaints/${complaintId}/evidence`),
    enabled: !!complaintId,
    // Large files are read in the background: keep polling while any file is still being processed.
    refetchInterval: (q) => (q.state.data?.some((e) => e.extraction_status === "processing") ? 2000 : false),
  });

export const VAULT_PAGE_SIZE = 20;
export const useVault = (p: { q?: string; category?: string; page?: number } = {}) => {
  const page = p.page ?? 1;
  return useQuery({
    queryKey: [...qk.vault, p.q ?? "", p.category ?? "", page],
    queryFn: () => apiPaged<VaultItem>("/evidence", { query: { q: p.q, category: p.category, limit: VAULT_PAGE_SIZE, offset: (page - 1) * VAULT_PAGE_SIZE } }),
    placeholderData: keepPreviousData,
  });
};

export const useEvidenceItem = (id: string | null) =>
  useQuery({ queryKey: qk.evidenceItem(id ?? ""), queryFn: () => api<EvidenceDetail>(`/evidence/${id}`), enabled: !!id });

export async function uploadEvidence(complaintId: string, file: File, category?: string): Promise<Evidence> {
  const form = new FormData();
  form.append("file", file);
  if (category) form.append("category", category);
  return api<Evidence>(`/complaints/${complaintId}/evidence`, { method: "POST", form });
}

export function useUploadEvidence(complaintId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { file: File; category?: string }) => uploadEvidence(complaintId, v.file, v.category),
    onSuccess: () => invalidateComplaint(qc, complaintId),
  });
}

export function useEvidenceActions() {
  const qc = useQueryClient();
  const done = () => { qc.invalidateQueries({ queryKey: ["evidence"] }); qc.invalidateQueries({ queryKey: qk.vault }); qc.invalidateQueries({ queryKey: ["evidence-item"] }); };
  return {
    setCategory: useMutation({
      mutationFn: (v: { id: string; category: string }) => api<Evidence>(`/evidence/${v.id}`, { method: "PATCH", body: { category: v.category } }),
      onSuccess: done,
    }),
    reprocess: useMutation({ mutationFn: (id: string) => api<Evidence>(`/evidence/${id}/reprocess`, { method: "POST" }), onSuccess: done }),
    remove: useMutation({ mutationFn: (id: string) => api<void>(`/evidence/${id}`, { method: "DELETE" }), onSuccess: done }),
  };
}

/* --------------------------------------------------------- investigation */
const RUNNING = ["pending", "running"];

export function useInvestigation(complaintId: string) {
  const qc = useQueryClient();
  return useQuery({
    queryKey: qk.investigation(complaintId),
    queryFn: async () => {
      const before = qc.getQueryData<Investigation | null>(qk.investigation(complaintId));
      const now = await notFoundAsNull(api<Investigation>(`/complaints/${complaintId}/investigation`));
      // The workflow runs in the background. When it stops (for example the filing package right after an approval), what it
      // wrote (draft, submission, tracker, timeline) appeared after those queries last ran, so they must be fetched again.
      if (before && now && RUNNING.includes(before.workflow_status) && !RUNNING.includes(now.workflow_status)) {
        // Not the investigation itself: it is being refreshed right now, and invalidating it from inside its own fetch
        // would start another fetch that still sees the old status, forever.
        invalidateComplaint(qc, complaintId, { except: qk.investigation(complaintId) });
      }
      return now;
    },
    enabled: !!complaintId,
    // Poll the real server state while the workflow is executing.
    refetchInterval: (q) => (q.state.data && RUNNING.includes(q.state.data.workflow_status) ? 2000 : false),
  });
}

export function useStartInvestigation(complaintId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api<Investigation>(`/complaints/${complaintId}/investigate`, { method: "POST" }),
    onSuccess: () => invalidateComplaint(qc, complaintId),
  });
}

export function useCancelInvestigation(complaintId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api<Investigation>(`/complaints/${complaintId}/investigation/cancel`, { method: "POST" }),
    onSuccess: () => invalidateComplaint(qc, complaintId),
  });
}

export function useResumeInvestigation(complaintId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api<Investigation>(`/complaints/${complaintId}/investigation/resume`, { method: "POST" }),
    onSuccess: () => invalidateComplaint(qc, complaintId),
  });
}

export function useSubmitAnswers(complaintId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (answers: Record<string, string>) =>
      api<Investigation>(`/complaints/${complaintId}/investigation/answers`, { method: "POST", body: { answers } }),
    onSuccess: () => invalidateComplaint(qc, complaintId),
  });
}

export interface LiveEvents {
  events: InvestigationEvent[];
  workflow_status: string | null;
  current_agent: string | null;
}

/**
 * Cursor-based polling of GET /investigation/events?after=<last id>. Events are appended as the server
 * records them; the interval only runs while the workflow is pending or running. Nothing here is simulated
 * on the client - every row shown comes from the API.
 */
export function useInvestigationEvents(complaintId: string, active: boolean, enabled = true) {
  const store = useRef<{ id: string; events: InvestigationEvent[] }>({ id: complaintId, events: [] });
  if (store.current.id !== complaintId) store.current = { id: complaintId, events: [] };

  const query = useQuery({
    queryKey: qk.events(complaintId),
    enabled: !!complaintId && enabled,   // before an investigation exists the endpoint answers 404: do not ask
    queryFn: async (): Promise<LiveEvents> => {
      const s = store.current;
      const last = s.events.length ? s.events[s.events.length - 1].id : 0;
      const page = await notFoundAsNull(api<EventsPage>(`/complaints/${complaintId}/investigation/events`, { query: { after: last } }));
      if (!page) return { events: s.events, workflow_status: null, current_agent: null };
      const known = new Set(s.events.map((e) => e.id));
      s.events = [...s.events, ...page.events.filter((e) => !known.has(e.id))];
      return { events: s.events, workflow_status: page.workflow_status, current_agent: page.current_agent };
    },
    refetchInterval: (q) => {
      const st = q.state.data?.workflow_status;
      return active || st === "running" || st === "pending" ? 1500 : false;
    },
  });
  const reset = useCallback(() => { store.current = { id: complaintId, events: [] }; }, [complaintId]);
  return { ...query, reset };
}

/* ---------------------------------------------------------------- drafts */
export const useDraft = (complaintId: string) =>
  useQuery({
    queryKey: qk.draft(complaintId),
    queryFn: () => notFoundAsNull(api<Draft>(`/complaints/${complaintId}/draft`)),
    enabled: !!complaintId,
  });

export const useDrafts = (complaintId: string) =>
  useQuery({
    queryKey: qk.drafts(complaintId),
    queryFn: async () => (await notFoundAsNull(api<Draft[]>(`/complaints/${complaintId}/drafts`))) ?? [],
    enabled: !!complaintId,
  });

export function useDraftActions(complaintId: string) {
  const qc = useQueryClient();
  const done = () => invalidateComplaint(qc, complaintId);
  return {
    regenerate: useMutation({
      mutationFn: (v: { draft_type?: string; revision_note?: string }) =>
        api<Draft>(`/complaints/${complaintId}/draft`, { method: "POST", body: v }),
      onSuccess: done,
    }),
    save: useMutation({
      mutationFn: (content: string) => api<Draft>(`/complaints/${complaintId}/draft`, { method: "PATCH", body: { content } }),
      onSuccess: done,
    }),
    approve: useMutation({
      mutationFn: (draft_id: string) => api<Approval>(`/complaints/${complaintId}/approve-draft`, { method: "POST", body: { draft_id } }),
      onSuccess: done,
    }),
  };
}

/* ----------------------------------------------- submission and tracking */
export const useSubmission = (complaintId: string) =>
  useQuery({
    queryKey: qk.submission(complaintId),
    queryFn: () => notFoundAsNull(api<Submission>(`/complaints/${complaintId}/submission`)),
    enabled: !!complaintId,
  });

export function useSubmissionActions(complaintId: string) {
  const qc = useQueryClient();
  const done = () => invalidateComplaint(qc, complaintId);
  return {
    record: useMutation({
      mutationFn: (v: { channel?: string; reference_number: string; submission_date: string; notes?: string }) =>
        api<Submission>(`/complaints/${complaintId}/submission`, { method: "POST", body: v }),
      onSuccess: done,
    }),
    update: useMutation({
      mutationFn: (v: { status?: string; reference_number?: string; notes?: string; company_response?: string }) =>
        api<Submission>(`/complaints/${complaintId}/submission`, { method: "PATCH", body: v }),
      onSuccess: done,
    }),
    simulate: useMutation({
      mutationFn: () => api<Submission>(`/complaints/${complaintId}/submission/simulate`, { method: "POST" }),
      onSuccess: done,
    }),
  };
}

export const useTracker = (complaintId: string) =>
  useQuery({ queryKey: qk.tracker(complaintId), queryFn: () => api<Tracker>(`/complaints/${complaintId}/tracker`), enabled: !!complaintId });

export function useFollowUpActions(complaintId: string) {
  const qc = useQueryClient();
  const done = () => invalidateComplaint(qc, complaintId);
  return {
    add: useMutation({
      mutationFn: (v: { kind?: string; note: string; due_date?: string | null }) =>
        api<FollowUp>(`/complaints/${complaintId}/follow-ups`, { method: "POST", body: v }),
      onSuccess: done,
    }),
    toggle: useMutation({
      mutationFn: (v: { id: string; completed: boolean }) =>
        api<FollowUp>(`/complaints/${complaintId}/follow-ups/${v.id}`, { method: "PATCH", body: { completed: v.completed } }),
      onSuccess: done,
    }),
  };
}

/* --------------------------------------------------------------- account */
export function useAccountActions() {
  const qc = useQueryClient();
  return {
    updateProfile: useMutation({
      mutationFn: (v: { name?: string; phone?: string | null; notification_prefs?: { email_updates: boolean; follow_up_reminders: boolean } }) =>
        api<User>("/auth/me", { method: "PATCH", body: v }),
      onSuccess: (u) => qc.setQueryData(qk.me, u),
    }),
    changePassword: useMutation({
      mutationFn: (v: { current_password: string; new_password: string }) => api<void>("/auth/change-password", { method: "POST", body: v }),
    }),
    deleteAccount: useMutation({
      mutationFn: (password: string) => api<void>("/auth/me", { method: "DELETE", body: { password } }),
    }),
    logoutAll: useMutation({
      mutationFn: () => api<void>("/auth/logout-all", { method: "POST" }),
    }),
    requestVerification: useMutation({
      mutationFn: () => api<{ message: string }>("/auth/verify-email/request", { method: "POST" }),
    }),
  };
}

export type MfaStatus = { enabled: boolean; recovery_codes_left: number };

export function useMfa() {
  const qc = useQueryClient();
  const refresh = () => { qc.invalidateQueries({ queryKey: ["mfa"] }); qc.invalidateQueries({ queryKey: qk.me }); };
  return {
    status: useQuery({ queryKey: ["mfa"], queryFn: () => api<MfaStatus>("/auth/mfa") }),
    setup: useMutation({
      mutationFn: (password: string) => api<{ secret: string; otpauth_uri: string; issuer: string }>("/auth/mfa/setup", { method: "POST", body: { password } }),
    }),
    enable: useMutation({
      mutationFn: (code: string) => api<{ recovery_codes: string[] }>("/auth/mfa/enable", { method: "POST", body: { code } }),
      onSuccess: refresh,
    }),
    disable: useMutation({
      mutationFn: (v: { password: string; code: string }) => api<void>("/auth/mfa/disable", { method: "POST", body: v }),
      onSuccess: refresh,
    }),
    regenerate: useMutation({
      mutationFn: (v: { password: string; code: string }) => api<{ recovery_codes: string[] }>("/auth/mfa/recovery-codes", { method: "POST", body: v }),
      onSuccess: refresh,
    }),
  };
}

/** Public (no session) calls for the emailed-link flows. */
export const authLinks = {
  forgot: (email: string) => api<{ message: string }>("/auth/forgot-password", { method: "POST", body: { email } }),
  reset: (token: string, new_password: string) => api<void>("/auth/reset-password", { method: "POST", body: { token, new_password } }),
  verify: (token: string) => api<void>("/auth/verify-email", { method: "POST", body: { token } }),
};

export type SecurityEvent = { event: string; outcome: string; created_at: string; ip?: string | null };
export const useSecurityActivity = () =>
  useQuery({ queryKey: ["security-activity"], queryFn: () => api<SecurityEvent[]>("/auth/me/activity"), staleTime: 30_000 });

/** Operator monitoring (ADMIN_EMAILS accounts only). Polled gently; each call is metadata only. */
export const useAdminOverview = (on: boolean) => useQuery({ queryKey: ["admin", "overview"], queryFn: () => api<AdminOverview>("/admin/overview"), enabled: on, refetchInterval: 15_000, retry: false });
export const ADMIN_PAGE_SIZE = 25;
export const useAdminExecutions = (on: boolean, page = 1) => useQuery({
  queryKey: ["admin", "executions", page],
  queryFn: () => apiPaged<AdminExecution>("/admin/executions", { query: { limit: ADMIN_PAGE_SIZE, offset: (page - 1) * ADMIN_PAGE_SIZE } }),
  enabled: on, refetchInterval: 15_000, retry: false, placeholderData: keepPreviousData,
});
export const useAdminUsage = (on: boolean, hours: number) => useQuery({ queryKey: ["admin", "usage", hours], queryFn: () => api<AdminUsage>("/admin/usage", { query: { hours } }), enabled: on, retry: false });
export const useAdminMetrics = (on: boolean) => useQuery({ queryKey: ["admin", "metrics"], queryFn: () => api<AdminMetrics>("/admin/metrics"), enabled: on, refetchInterval: 15_000, retry: false });
export const useAdminAudit = (on: boolean, page = 1) => useQuery({
  queryKey: ["admin", "audit", page],
  queryFn: () => apiPaged<AdminAuditRow>("/admin/audit", { query: { limit: ADMIN_PAGE_SIZE, offset: (page - 1) * ADMIN_PAGE_SIZE } }),
  enabled: on, retry: false, placeholderData: keepPreviousData,
});
