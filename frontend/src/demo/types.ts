/* eslint-disable @typescript-eslint/no-explicit-any */
/** The recorded fixtures and the engine work on plain JSON shaped like the API's responses (src/api/types.ts has the typed views). */
export type J = Record<string, any>;

export interface Sub { from: string; to: string }

export interface EvidenceRec {
  id: string;
  kind: "sample" | "upload";
  /** For samples: the evidence id in the recorded fixture (before id remapping). */
  src?: string;
  filename: string;
  mime: string;
  size: number;
  category: string;
  createdAt: number;
}

export interface DraftRec {
  id: string;
  version: number;
  draft_type: string;
  content: string;
  origin: string;
  validation_status: string;
  validation_warnings: string[];
  references: J | null;
  createdAt: number;
  approvedAt?: number;
}

export interface FollowUpRec { id: string; kind: string; note: string; due_date: string | null; completed: boolean; created_at: string }

export interface SubmissionRec {
  id: string; channel: string; reference_number: string | null; submission_date: string | null; status: string;
  notes: string | null; company_response: string | null; createdAt: number; updatedAt: number;
}

export interface ComplaintRec {
  id: string;
  scenario: string;
  createdAt: number;
  updatedAt: number;
  payload: J;
  subs: Sub[];
  amountFrom: number | null;
  amountTo: number | null;
  evidence: EvidenceRec[];
  run?: { startedAt: number; cancelledAt?: number };
  approval?: { at: number; draftId: string };
  drafts: DraftRec[];
  /** Id of the draft shown as "current" when a user version exists. */
  submission?: SubmissionRec;
  followUps: FollowUpRec[];
  seq: number;
}

export interface DemoState {
  v: 1;
  user: J | null;
  complaints: ComplaintRec[];
  counter: number;
}
