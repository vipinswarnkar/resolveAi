# Database Schema

Tables are defined in `backend/app/models` and created by the Alembic migrations in `backend/migrations/versions` (`0001` to `0006`; see below). The column
reference below is **generated from the SQLAlchemy models** by `backend/scripts/gen_reference.py`; CI fails if it is stale.
Do not edit between the markers. Types are portable (`Uuid`, `JSON`, `DateTime(timezone=True)`), so the same schema runs
on PostgreSQL (production) and SQLite (local and tests); on PostgreSQL `Uuid` is a native `uuid` and `JSON` is `json`.

## Relationships

```
users 1 ──< complaints 1 ──< evidence
                       │ 1 ──< complaint_drafts          (versioned; approved_at marks the approved version)
                       │ 1 ──< investigations 1 ──< agent_executions
                       │                       1 ──< investigation_events   (append-only; the UI polls this)
                       │                       1 ──< research_sources
                       │ 1 ──< submissions               (channel, status, reference number, preparation package)
                       │ 1 ──< follow_ups
                       └ 1 ──< complaint_events          (user-visible timeline)
```

Every user-owned table is reachable only through `complaints.user_id`, and the repositories filter on it. Deleting a user
or a complaint cascades to everything beneath it (ORM cascades and `ON DELETE CASCADE`). Uploaded files live on disk under
`STORAGE_DIR` with server-generated names; account deletion removes the files first, then the rows.

## Migrations

| Id | Adds |
|---|---|
| `0001_initial_schema` | users, complaints, evidence, drafts, investigations (+ events, executions, sources), submissions, follow-ups, complaint events |
| `0002_agent_execution_usage` | token, cost and provider usage columns on `agent_executions` |
| `0003_email_tokens_deliveries` | `email_tokens` (hashed, single-use) and `email_deliveries` (masked address, no body) |
| `0004_token_version_audit_events` | `users.token_version` (session revocation) and `audit_events` |
| `0005_cancel_resume_and_indexes` | cancellation fields on investigations, and the composite indexes behind list, vault and polling queries |
| `0006_security_hardening` | `refresh_tokens` (single-use, grouped in families), MFA columns on `users`, `mfa_recovery_codes`, hash-chain columns (`seq`, `prev_hash`, `row_hash`) on `audit_events` |

Apply with `alembic upgrade head` (the production compose overlay does it in a one-shot `migrate` job). CI runs
`upgrade head` → `check` → `downgrade base` → `upgrade head` on PostgreSQL 16, and `alembic check` fails if the models and the
migrations disagree. Back up before upgrading; do not rely on `downgrade` in production (it can discard data).

## Security-related tables

* `refresh_tokens`: one row per issued refresh token, keyed by its `jti`, with `family_id` (one family per sign-in),
  `used_at` and `revoked_at`. Rotation marks the old row used and inserts a new one in the same family; reuse revokes the family.
* `mfa_recovery_codes`: hashed, single-use. The TOTP seed on `users` is stored encrypted (Fernet).
* `audit_events`: append-only by convention; `seq` increases by one, `prev_hash` is the previous row's `row_hash`, and
  `row_hash` is a SHA-256 over the canonical fields plus `prev_hash`. `scripts/verify_audit_chain.py` checks it. The
  retention job deletes only from the oldest end, so the chain stays verifiable.

## Indexes and transactions

Besides primary keys and foreign-key indexes, the models declare these secondary indexes (each commented in the model with the
query it serves): `complaints (user_id, status)` and `(user_id, updated_at)` for the complaint list; `investigations
(complaint_id, created_at)` for "latest investigation" and `(workflow_status, updated_at)` for stale-run recovery;
`investigation_events (investigation_id, id)` for polling; `agent_executions (investigation_id, started_at)` and `(started_at)`
for the operations page; `evidence (extraction_status)` for stuck-extraction recovery; `complaint_events (complaint_id,
created_at)`; `follow_ups (completed, due_date)` for the reminder scan; `email_deliveries (to_hash, created_at)` for the e-mail
caps; `refresh_tokens (user_id, family_id)`; `audit_events (user_id, created_at)`. They were chosen from the queries the code
issues and have **not been tuned against production-sized data**.

Each request uses one session and commits at the end of the operation. Row locks (`SELECT ... FOR UPDATE`, a no-op on SQLite)
are used where two requests could race on the same row: refresh-token rotation and MFA recovery-code use. The audit chain
does not lock; a unique index on `seq` makes two concurrent writers collide, and the loser retries. "One active investigation
per complaint" is enforced by a check in the service, not by a database constraint, so it is not safe against two simultaneous
requests on separate processes. That is a known limitation.

## Notes on specific columns

* `investigations.*_result` columns are JSON snapshots of each agent's validated output, mirrored from the LangGraph state
  so the UI never reads the checkpoint. The shapes are the Pydantic models in `app/agents/schemas.py`.
* `investigation_events.id` is an auto-increment integer, used as the polling cursor (`?after=<id>`).
* `complaint_drafts` rows are never overwritten: an edit or regeneration inserts a new `version`, with `origin`,
  `validation_status` (`pass` / `warn` / `fail`) and `validation_warnings`.
* `submissions.is_simulated` and `investigations.is_simulated` record that the data came from mock providers.
* LangGraph's own checkpoint tables are created by the checkpointer (in `STORAGE_DIR/checkpoints.sqlite` by default, or in
  PostgreSQL with `CHECKPOINT_BACKEND=postgres`); they are not managed by Alembic and are not listed here.

## Tables

> The *Type* column is rendered with SQLAlchemy's generic dialect, so `Uuid` columns appear as `CHAR(32)` and timestamps
> without a zone. On PostgreSQL they are created as native `uuid` and `timestamp with time zone`.

<!-- BEGIN GENERATED -->
### `agent_executions`

| Column | Type | Null | Notes |
|---|---|---|---|
| `investigation_id` | CHAR(32) | no | FK -> `investigations.id`, ON DELETE CASCADE; indexed |
| `agent_name` | VARCHAR(50) | no |  |
| `status` | VARCHAR(20) | no |  |
| `attempt` | INTEGER | no |  |
| `input_summary` | TEXT | yes |  |
| `output_summary` | TEXT | yes |  |
| `error_message` | TEXT | yes |  |
| `started_at` | DATETIME | no |  |
| `completed_at` | DATETIME | yes |  |
| `llm_provider` | VARCHAR(30) | yes |  |
| `llm_model` | VARCHAR(100) | yes |  |
| `llm_calls` | INTEGER | no |  |
| `llm_failed_calls` | INTEGER | no |  |
| `input_tokens` | INTEGER | no |  |
| `output_tokens` | INTEGER | no |  |
| `cost_usd` | FLOAT | yes |  |
| `llm_latency_ms` | INTEGER | no |  |
| `id` | CHAR(32) | no | PK |

### `audit_events`

| Column | Type | Null | Notes |
|---|---|---|---|
| `created_at` | DATETIME | no | indexed |
| `event` | VARCHAR(40) | no | indexed |
| `outcome` | VARCHAR(10) | no |  |
| `user_id` | CHAR(32) | yes |  |
| `request_id` | VARCHAR(64) | yes |  |
| `ip` | VARCHAR(45) | yes |  |
| `detail` | JSON | yes |  |
| `seq` | BIGINT | yes | unique |
| `prev_hash` | VARCHAR(64) | yes |  |
| `row_hash` | VARCHAR(64) | yes |  |
| `id` | CHAR(32) | no | PK |

### `complaint_drafts`

| Column | Type | Null | Notes |
|---|---|---|---|
| `complaint_id` | CHAR(32) | no | FK -> `complaints.id`, ON DELETE CASCADE; indexed |
| `version` | INTEGER | no |  |
| `draft_type` | VARCHAR(30) | no |  |
| `content` | TEXT | no |  |
| `origin` | VARCHAR(20) | no |  |
| `validation_status` | VARCHAR(20) | no |  |
| `validation_warnings` | JSON | yes |  |
| `references` | JSON | yes |  |
| `approved_at` | DATETIME | yes |  |
| `created_at` | DATETIME | no |  |
| `id` | CHAR(32) | no | PK |

Composite unique constraints: `uq_draft_version`.

### `complaint_events`

| Column | Type | Null | Notes |
|---|---|---|---|
| `complaint_id` | CHAR(32) | no | FK -> `complaints.id`, ON DELETE CASCADE; indexed |
| `event_type` | VARCHAR(50) | no |  |
| `description` | TEXT | no |  |
| `metadata` | JSON | yes |  |
| `created_at` | DATETIME | no |  |
| `id` | CHAR(32) | no | PK |

### `complaints`

| Column | Type | Null | Notes |
|---|---|---|---|
| `user_id` | CHAR(32) | no | FK -> `users.id`, ON DELETE CASCADE; indexed |
| `title` | VARCHAR(200) | no |  |
| `description` | TEXT | no |  |
| `company_name` | VARCHAR(200) | no |  |
| `product_or_service` | VARCHAR(200) | yes |  |
| `order_reference` | VARCHAR(100) | yes |  |
| `category` | VARCHAR(40) | no |  |
| `transaction_amount` | NUMERIC(12, 2) | yes |  |
| `transaction_date` | DATE | yes |  |
| `desired_resolution` | TEXT | yes |  |
| `status` | VARCHAR(30) | no | indexed |
| `prior_contact_date` | DATE | yes |  |
| `prior_contact_summary` | TEXT | yes |  |
| `consumer_phone` | VARCHAR(20) | yes |  |
| `consumer_address` | TEXT | yes |  |
| `id` | CHAR(32) | no | PK |
| `created_at` | DATETIME | no |  |
| `updated_at` | DATETIME | no |  |

### `email_deliveries`

| Column | Type | Null | Notes |
|---|---|---|---|
| `user_id` | CHAR(32) | yes | FK -> `users.id`, ON DELETE CASCADE; indexed |
| `template` | VARCHAR(40) | no |  |
| `to_masked` | VARCHAR(120) | no |  |
| `to_hash` | VARCHAR(64) | no |  |
| `status` | VARCHAR(20) | no |  |
| `attempts` | INTEGER | no |  |
| `error` | VARCHAR(200) | yes |  |
| `provider` | VARCHAR(30) | yes |  |
| `dedupe_key` | VARCHAR(120) | yes | unique |
| `context` | JSON | yes |  |
| `created_at` | DATETIME | no |  |
| `sent_at` | DATETIME | yes |  |
| `id` | CHAR(32) | no | PK |

### `email_tokens`

| Column | Type | Null | Notes |
|---|---|---|---|
| `user_id` | CHAR(32) | no | FK -> `users.id`, ON DELETE CASCADE; indexed |
| `purpose` | VARCHAR(30) | no |  |
| `token_hash` | VARCHAR(64) | no | unique |
| `expires_at` | DATETIME | no |  |
| `used_at` | DATETIME | yes |  |
| `created_at` | DATETIME | no |  |
| `id` | CHAR(32) | no | PK |

### `evidence`

| Column | Type | Null | Notes |
|---|---|---|---|
| `complaint_id` | CHAR(32) | no | FK -> `complaints.id`, ON DELETE CASCADE; indexed |
| `original_filename` | VARCHAR(255) | no |  |
| `storage_path` | VARCHAR(500) | no |  |
| `mime_type` | VARCHAR(100) | no |  |
| `file_size` | INTEGER | no |  |
| `category` | VARCHAR(30) | no |  |
| `extraction_status` | VARCHAR(20) | no |  |
| `extracted_text` | TEXT | yes |  |
| `metadata` | JSON | yes |  |
| `created_at` | DATETIME | no |  |
| `id` | CHAR(32) | no | PK |

### `follow_ups`

| Column | Type | Null | Notes |
|---|---|---|---|
| `complaint_id` | CHAR(32) | no | FK -> `complaints.id`, ON DELETE CASCADE; indexed |
| `kind` | VARCHAR(30) | no |  |
| `note` | TEXT | no |  |
| `due_date` | DATE | yes |  |
| `completed` | BOOLEAN | no |  |
| `created_at` | DATETIME | no |  |
| `id` | CHAR(32) | no | PK |

### `investigation_events`

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | INTEGER | no | PK |
| `investigation_id` | CHAR(32) | no | FK -> `investigations.id`, ON DELETE CASCADE; indexed |
| `event_type` | VARCHAR(40) | no |  |
| `agent_name` | VARCHAR(50) | yes |  |
| `message` | TEXT | no |  |
| `payload` | JSON | yes |  |
| `created_at` | DATETIME | no |  |

### `investigations`

| Column | Type | Null | Notes |
|---|---|---|---|
| `complaint_id` | CHAR(32) | no | FK -> `complaints.id`, ON DELETE CASCADE; indexed |
| `workflow_status` | VARCHAR(30) | no |  |
| `current_agent` | VARCHAR(50) | yes |  |
| `is_simulated` | BOOLEAN | no |  |
| `intake_result` | JSON | yes |  |
| `evidence_result` | JSON | yes |  |
| `policy_result` | JSON | yes |  |
| `rights_result` | JSON | yes |  |
| `eligibility_result` | JSON | yes |  |
| `final_result` | JSON | yes |  |
| `missing_information` | JSON | yes |  |
| `user_answers` | JSON | yes |  |
| `error_message` | TEXT | yes |  |
| `cancel_requested_at` | DATETIME | yes |  |
| `resume_count` | INTEGER | no |  |
| `id` | CHAR(32) | no | PK |
| `created_at` | DATETIME | no |  |
| `updated_at` | DATETIME | no |  |

### `mfa_recovery_codes`

| Column | Type | Null | Notes |
|---|---|---|---|
| `user_id` | CHAR(32) | no | FK -> `users.id`, ON DELETE CASCADE; indexed |
| `code_hash` | VARCHAR(64) | no |  |
| `used_at` | DATETIME | yes |  |
| `id` | CHAR(32) | no | PK |

### `refresh_tokens`

| Column | Type | Null | Notes |
|---|---|---|---|
| `jti` | VARCHAR(32) | no | PK |
| `user_id` | CHAR(32) | no | FK -> `users.id`, ON DELETE CASCADE |
| `family_id` | VARCHAR(32) | no | indexed |
| `created_at` | DATETIME | no |  |
| `expires_at` | DATETIME | no | indexed |
| `used_at` | DATETIME | yes |  |
| `revoked_at` | DATETIME | yes |  |

### `research_sources`

| Column | Type | Null | Notes |
|---|---|---|---|
| `investigation_id` | CHAR(32) | no | FK -> `investigations.id`, ON DELETE CASCADE; indexed |
| `title` | VARCHAR(300) | no |  |
| `url` | VARCHAR(600) | yes |  |
| `source_type` | VARCHAR(30) | no |  |
| `retrieved_at` | DATETIME | no |  |
| `extracted_content` | TEXT | yes |  |
| `relevance_score` | FLOAT | yes |  |
| `verification_status` | VARCHAR(30) | no |  |
| `id` | CHAR(32) | no | PK |

### `stored_files`

| Column | Type | Null | Notes |
|---|---|---|---|
| `key` | VARCHAR(500) | no | PK |
| `data` | BLOB | no |  |
| `content_type` | VARCHAR(120) | yes |  |
| `size` | INTEGER | no |  |
| `created_at` | DATETIME | no |  |

### `submissions`

| Column | Type | Null | Notes |
|---|---|---|---|
| `complaint_id` | CHAR(32) | no | FK -> `complaints.id`, ON DELETE CASCADE; indexed |
| `channel` | VARCHAR(30) | no |  |
| `reference_number` | VARCHAR(100) | yes |  |
| `submission_date` | DATE | yes |  |
| `status` | VARCHAR(30) | no |  |
| `notes` | TEXT | yes |  |
| `company_response` | TEXT | yes |  |
| `is_simulated` | BOOLEAN | no |  |
| `preparation` | JSON | yes |  |
| `revision` | INTEGER | no |  |
| `id` | CHAR(32) | no | PK |
| `created_at` | DATETIME | no |  |
| `updated_at` | DATETIME | no |  |

### `users`

| Column | Type | Null | Notes |
|---|---|---|---|
| `name` | VARCHAR(120) | no |  |
| `email` | VARCHAR(254) | no | unique; indexed |
| `hashed_password` | VARCHAR(128) | no |  |
| `phone` | VARCHAR(20) | yes |  |
| `email_verified_at` | DATETIME | yes |  |
| `token_version` | INTEGER | no |  |
| `mfa_secret_enc` | VARCHAR(255) | yes |  |
| `mfa_enabled_at` | DATETIME | yes |  |
| `mfa_last_step` | INTEGER | yes |  |
| `is_demo` | BOOLEAN | no |  |
| `demo_expires_at` | DATETIME | yes | indexed |
| `notification_prefs` | JSON | no |  |
| `id` | CHAR(32) | no | PK |
| `created_at` | DATETIME | no |  |
| `updated_at` | DATETIME | no |  |
<!-- END GENERATED -->
