import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, health } from "./client";
import type { components } from "./schema";

export type DemoInfo = components["schemas"]["DemoInfoOut"];
export type DemoScenario = components["schemas"]["DemoScenarioOut"];

/** Is this the public demo, and what are its limits? Public, so it also works before a guest session exists. */
export const useDemoInfo = () =>
  useQuery({
    queryKey: ["demo-info"],
    queryFn: () => api<DemoInfo>("/demo/info", { auth: false }),
    staleTime: 5 * 60_000,
    retry: 3,
  });

/**
 * The free backend sleeps when idle and needs up to about a minute to wake. This polls /health (patiently) so the UI
 * can say what is going on instead of showing a generic network error.
 */
export const useServerWake = () =>
  useQuery({
    queryKey: ["server-wake"],
    queryFn: health,
    retry: 15,
    retryDelay: (n) => Math.min(1500 * 1.4 ** n, 6000),
    staleTime: 60_000,
    refetchOnWindowFocus: false,
  });

export function useResetDemo() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (scenario?: string) =>
      api<{ complaint_id: string }>("/demo/reset", { method: "POST", body: scenario ? { scenario } : {} }),
    onSuccess: () => { qc.clear(); },
  });
}

export function useAddSample() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (scenario: string) =>
      api<{ complaint_id: string }>("/demo/samples", { method: "POST", body: { scenario } }),
    onSuccess: () => { void qc.invalidateQueries({ queryKey: ["complaints"] }); void qc.invalidateQueries({ queryKey: ["dashboard"] }); },
  });
}
