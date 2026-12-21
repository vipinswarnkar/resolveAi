# Database Schema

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
| `id` | CHAR(32) | no | PK |
| `created_at` | DATETIME | no |  |
| `updated_at` | DATETIME | no |  |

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
| `notification_prefs` | JSON | no |  |
| `id` | CHAR(32) | no | PK |
| `created_at` | DATETIME | no |  |
| `updated_at` | DATETIME | no |  |
<!-- END GENERATED -->
