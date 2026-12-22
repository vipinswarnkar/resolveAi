# API Documentation

Base path: `/api/v1`. Interactive docs (Swagger UI) are served by the running backend at `/docs`, and the machine-readable
schema at `/openapi.json`. The endpoint table below is **generated from the code** by
`backend/scripts/gen_reference.py`; CI fails if it is stale. Do not edit between the markers.

## Conventions

**Authentication.** `POST /auth/register` returns `{user, tokens: {access_token, refresh_token, token_type}}`. `POST /auth/login` returns
the same, **or** (for accounts with two-step verification on) `{mfa_required: true, mfa_token}`; send that token and a code to
`POST /auth/mfa/verify` to finish signing in. Send `Authorization: Bearer <access_token>` on every protected endpoint. When
the access token expires (default 30 minutes) call `POST /auth/refresh` with the refresh token (default 7 days). **Refresh
tokens are single-use**: each refresh returns a new pair, and presenting an already-used token (other than a replay within
`REFRESH_REUSE_LEEWAY_SECONDS`) ends every session of that user with `401`. `/health`, register, login, MFA verify, refresh,
forgot/reset password and e-mail verification are public; everything else needs a token.

**Errors** all use one envelope:

```json
{"error": {"code": "validation_error", "message": "Request validation failed", "details": [{"field": "email", "message": "..."}]}}
```

| Status | `code` | Meaning |
|---|---|---|
| 401 | `unauthorized` | Missing, expired or invalid token, or wrong credentials |
| 404 | `not_found` | Does not exist **or belongs to another user** (existence is never revealed) |
| 403 | `forbidden` | Authenticated but not allowed |
| 409 | `conflict` / `invalid_workflow_state` | e.g. an investigation is already running; nothing is waiting for approval; email already registered; the same filing (channel + reference number) is already recorded for the complaint |
| 413 | `file_too_large` | Upload over `MAX_UPLOAD_MB` |
| 422 | `validation_error` | Bad input, an upload whose content does not match its extension, approving a draft that failed validation, or a PDF export of a draft containing characters the PDF fonts cannot draw (Hindi and other Indian scripts: use `format=txt`) |
| 429 | `rate_limited` | Auth endpoints: more than `RATE_LIMIT_PER_MINUTE` per client and path (shared across API processes when Redis is used); also an e-mail or export limit |
| 429 | `budget_exceeded` | A per-user, per-investigation or global spending cap (`BUDGET_*`) was reached. The message says which scope; nothing was run |
| 502 | `provider_error` | A configured external provider failed (network, bad response) |
| 503 | `provider_not_configured` | `MOCK_MODE=false` and a required provider credential is missing |

**Pagination and filters.** `GET /complaints` and the vault return `{items, total, page, page_size}` for `page` / `page_size`
and accept `q` (matches title, company and text), `status`, `category`, `sort` and `order`. `status` takes one status, a
comma-separated list (`status=pending,needs_info`) or the word `active` (every open status). Other list endpoints accept
`limit` (1-500) and `offset`; without `limit` they return everything, as before. **Every list response carries an
`X-Total-Count` header** with the number of rows matching the filters before slicing (exposed to browsers through CORS).
Admin lists (executions, audit) are paged the same way.

**Investigations are asynchronous.** `POST /complaints/{id}/investigate` returns `202` immediately with the
investigation in `pending` (or already paused, with the inline runner). Poll `GET /complaints/{id}/investigation/events?after=<last_event_id>`
for the real event log and `GET /complaints/{id}/investigation` for results. `workflow_status` is one of `pending`,
`running`, `needs_info`, `awaiting_approval`, `completed`, `failed`, `cancelled`.

**Uploads** are `multipart/form-data` with a `file` part and a `category` field. Allowed types are checked by extension
and by content signature, and the size is capped.

**Verification labels.** Findings carry `verification_status`: `verified_source`, `ai_generated`, `needs_verification` or
`simulated`. Results produced in mock mode set `is_simulated: true`. Nothing in the API is legal advice.

**Nothing is filed by the API.** `POST /complaints/{id}/submission` records that *the user* filed on a portal and
stores the reference number they report. `POST /complaints/{id}/submission/simulate` exists in mock mode only and is
rejected otherwise.

## Endpoints

<!-- BEGIN GENERATED -->
| Method | Path | Auth | Request | Response | Summary |
|---|---|---|---|---|---|
| POST | `/api/v1/auth/register` | public | RegisterRequest | 201 AuthResponse | Create an account |
| POST | `/api/v1/auth/login` | public | LoginRequest | 200 LoginResponse | Log in with email and password (returns mfa_required when two-step verification is on) |
| POST | `/api/v1/auth/mfa/verify` | public | MfaVerifyRequest | 200 AuthResponse | Finish sign-in with an authenticator code or a recovery code |
| GET | `/api/v1/auth/mfa` | Bearer JWT | - | 200 MfaStatusOut | Is two-step verification on? |
| POST | `/api/v1/auth/mfa/setup` | Bearer JWT | MfaPasswordRequest | 200 MfaSetupOut | Start two-step verification: returns the authenticator secret (nothing is enforced yet) |
| POST | `/api/v1/auth/mfa/enable` | Bearer JWT | MfaCodeRequest | 200 RecoveryCodesOut | Confirm the first code to turn two-step verification on; returns recovery codes once |
| POST | `/api/v1/auth/mfa/disable` | Bearer JWT | MfaDisableRequest | 204 none | Turn two-step verification off (password and a current code required) |
| POST | `/api/v1/auth/mfa/recovery-codes` | Bearer JWT | MfaDisableRequest | 200 RecoveryCodesOut | Replace the recovery codes (password and a current code required) |
| POST | `/api/v1/auth/refresh` | public | RefreshRequest | 200 TokenResponse | Exchange a refresh token for a new token pair |
| POST | `/api/v1/auth/logout` | public | RefreshRequest | 204 none | Sign out this device: revokes its refresh-token family and clears the cookie |
| POST | `/api/v1/auth/logout-all` | Bearer JWT | - | 204 none | Sign out of every device: invalidates all issued tokens |
| GET | `/api/v1/auth/me` | Bearer JWT | - | 200 UserOut | Current user |
| DELETE | `/api/v1/auth/me` | Bearer JWT | DeleteAccountRequest | 204 none | Delete my account and data |
| PATCH | `/api/v1/auth/me` | Bearer JWT | UpdateProfileRequest | 200 UserOut | Update profile / notification preferences |
| POST | `/api/v1/auth/change-password` | Bearer JWT | ChangePasswordRequest | 204 none | Change password |
| POST | `/api/v1/auth/forgot-password` | public | ForgotPasswordRequest | 202 MessageResponse | Email a password-reset link |
| POST | `/api/v1/auth/reset-password` | public | ResetPasswordRequest | 204 none | Set a new password using an emailed token |
| POST | `/api/v1/auth/verify-email/request` | Bearer JWT | - | 202 MessageResponse | Email me a verification link |
| POST | `/api/v1/auth/verify-email` | public | VerifyEmailRequest | 204 none | Confirm an email address using an emailed token |
| GET | `/api/v1/auth/me/export` | Bearer JWT | - | 200 file | Download everything held about me as JSON |
| GET | `/api/v1/auth/me/activity` | Bearer JWT | - | 200 SecurityEventOut[] | My recent security events (query: limit, offset) |
| GET | `/api/v1/demo/info` | public | - | 200 DemoInfoOut | Is this the public demo, and what are its limits? |
| POST | `/api/v1/demo/session` | public | DemoSessionRequest | 201 DemoSessionOut | Start a guest session with a sample complaint (no sign-up) |
| POST | `/api/v1/demo/reset` | Bearer JWT | DemoSessionRequest | 200 ComplaintRef | Delete this guest's data and restore the starting sample complaint |
| POST | `/api/v1/demo/samples` | Bearer JWT | DemoSessionRequest | 201 ComplaintRef | Add another sample complaint (within the guest's limits) |
| GET | `/api/v1/admin/overview` | Bearer JWT | - | 200 AdminOverview | Runtime configuration summary and counts |
| GET | `/api/v1/admin/executions` | Bearer JWT | - | 200 ExecutionRow[] | Recent agent executions (durations, tokens, cost) (query: limit, offset, agent, status) |
| GET | `/api/v1/admin/usage` | Bearer JWT | - | 200 UsageReport | LLM usage and estimated cost by provider/model (from the database) (query: hours) |
| GET | `/api/v1/admin/metrics` | Bearer JWT | - | 200 AdminMetrics | In-process request, provider and agent metrics (this process only) |
| GET | `/api/v1/admin/audit` | Bearer JWT | - | 200 AuditRow[] | Recent audit events across all users (query: limit, offset, event, outcome) |
| POST | `/api/v1/complaints` | Bearer JWT | ComplaintCreate | 201 ComplaintOut | Create a complaint |
| GET | `/api/v1/complaints` | Bearer JWT | - | 200 Page | List my complaints (search, filter, sort, paginate) (query: q, status, category, sort, order, page, page_size) |
| GET | `/api/v1/complaints/{complaint_id}` | Bearer JWT | - | 200 ComplaintOut | Get a complaint |
| PATCH | `/api/v1/complaints/{complaint_id}` | Bearer JWT | ComplaintUpdate | 200 ComplaintOut | Update a complaint |
| DELETE | `/api/v1/complaints/{complaint_id}` | Bearer JWT | - | 204 none | Delete a complaint and its evidence |
| GET | `/api/v1/complaints/{complaint_id}/timeline` | Bearer JWT | - | 200 ComplaintEventOut[] | Complaint timeline (query: event_type, limit, offset) |
| POST | `/api/v1/complaints/{complaint_id}/evidence` | Bearer JWT | Body_upload_evidence_api_v1_complaints__complaint_id__evidence_post | 201 EvidenceOut | Upload an evidence file (PDF, image, text, email export) |
| GET | `/api/v1/complaints/{complaint_id}/evidence` | Bearer JWT | - | 200 EvidenceOut[] | List evidence for a complaint (query: limit, offset) |
| GET | `/api/v1/evidence` | Bearer JWT | - | 200 VaultItem[] | Evidence Vault: all my evidence (query: q, category, extraction_status, limit, offset) |
| GET | `/api/v1/evidence/{evidence_id}` | Bearer JWT | - | 200 EvidenceDetail | Evidence detail with extracted text |
| PATCH | `/api/v1/evidence/{evidence_id}` | Bearer JWT | EvidenceUpdate | 200 EvidenceOut | Change category |
| DELETE | `/api/v1/evidence/{evidence_id}` | Bearer JWT | - | 204 none | Delete an evidence file |
| POST | `/api/v1/evidence/{evidence_id}/reprocess` | Bearer JWT | - | 200 EvidenceOut | Re-run text extraction |
| GET | `/api/v1/evidence/{evidence_id}/download` | Bearer JWT | - | 200 file | Download the original file (owner only) |
| GET | `/api/v1/dashboard/summary` | Bearer JWT | - | 200 DashboardSummary | Dashboard statistics from the database |
| POST | `/api/v1/complaints/{complaint_id}/investigate` | Bearer JWT | - | 202 InvestigationOut | Start the multi-agent investigation |
| GET | `/api/v1/complaints/{complaint_id}/investigation` | Bearer JWT | - | 200 InvestigationOut | Latest investigation with agent results, executions and sources |
| GET | `/api/v1/complaints/{complaint_id}/investigation/events` | Bearer JWT | - | 200 EventsOut | Real workflow events (poll with ?after=<last_event_id>) (query: after) |
| POST | `/api/v1/complaints/{complaint_id}/investigation/cancel` | Bearer JWT | - | 202 InvestigationOut | Cancel the investigation (paused runs end now; running ones stop at the next step) |
| POST | `/api/v1/complaints/{complaint_id}/investigation/resume` | Bearer JWT | - | 202 InvestigationOut | Resume a failed investigation from its last checkpoint |
| POST | `/api/v1/complaints/{complaint_id}/investigation/answers` | Bearer JWT | AnswersRequest | 200 InvestigationOut | Provide missing information and resume the investigation |
| POST | `/api/v1/complaints/{complaint_id}/draft` | Bearer JWT | DraftGenerateRequest | 201 DraftOut | Generate (or regenerate) a draft as a new version |
| GET | `/api/v1/complaints/{complaint_id}/draft` | Bearer JWT | - | 200 DraftOut | Latest draft version |
| PATCH | `/api/v1/complaints/{complaint_id}/draft` | Bearer JWT | DraftEditRequest | 200 DraftOut | Save your edits as a new version (re-validated) |
| GET | `/api/v1/complaints/{complaint_id}/drafts` | Bearer JWT | - | 200 DraftOut[] | All draft versions (query: limit, offset) |
| POST | `/api/v1/complaints/{complaint_id}/approve-draft` | Bearer JWT | ApproveDraftRequest | 200 ApprovalOut | Approve a draft (human-in-the-loop gate) and prepare the filing package |
| GET | `/api/v1/complaints/{complaint_id}/draft/export` | Bearer JWT | - | 200 file | Download a draft as .txt or .pdf (query: format, version) |
| POST | `/api/v1/complaints/{complaint_id}/submission` | Bearer JWT | SubmissionRecord | 201 SubmissionOut | Record that you filed on the official channel (reference number + date) |
| GET | `/api/v1/complaints/{complaint_id}/submission` | Bearer JWT | - | 200 SubmissionOut | Latest submission, including the guided filing package |
| PATCH | `/api/v1/complaints/{complaint_id}/submission` | Bearer JWT | SubmissionUpdate | 200 SubmissionOut | Update status, reference number, notes or record the company's response |
| GET | `/api/v1/complaints/{complaint_id}/submissions` | Bearer JWT | - | 200 SubmissionOut[] | Submission history (query: limit, offset) |
| POST | `/api/v1/complaints/{complaint_id}/submission/simulate` | Bearer JWT | - | 200 SubmissionOut | MOCK_MODE only: simulate filing (clearly labelled; nothing is filed) |
| POST | `/api/v1/complaints/{complaint_id}/follow-ups` | Bearer JWT | FollowUpCreate | 201 FollowUpOut | Add a follow-up, reminder, company response or escalation note |
| GET | `/api/v1/complaints/{complaint_id}/follow-ups` | Bearer JWT | - | 200 FollowUpOut[] | Follow-up history (query: completed, limit, offset) |
| PATCH | `/api/v1/complaints/{complaint_id}/follow-ups/{follow_up_id}` | Bearer JWT | FollowUpUpdate | 200 FollowUpOut | Mark a follow-up done / not done |
| GET | `/api/v1/complaints/{complaint_id}/tracker` | Bearer JWT | - | 200 TrackerOut | Resolution tracker: stage, reference, response and next recommended action |
| GET | `/health` | public | - | 200 object | Liveness and database check (always HTTP 200; read the body) |
| GET | `/health/ready` | public | - | 200 object | Readiness: HTTP 503 when the database or queue is down |
<!-- END GENERATED -->
