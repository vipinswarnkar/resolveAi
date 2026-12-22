# Agent Workflow

An investigation is a [LangGraph](https://langchain-ai.github.io/langgraph/) graph. A **supervisor** decides which
specialised agent runs next, every agent returns to the supervisor, and the graph **pauses** at two human
checkpoints. Everything below is what the code does today; the behaviour is covered by
`backend/tests/test_workflow.py`, `test_agents.py` and `test_scenarios.py`.

## Graph

```
                          ┌───────────────────────────── supervisor ─────────────────────────────┐
                          │   (conditional edge on state["next"], pure function of the state)    │
                          └──┬───────┬───────┬───────┬───────────┬──────────┬────────┬───────────┘
                             ▼       ▼       ▼       ▼           ▼          ▼        ▼
                          intake  evidence  policy  rights   eligibility  drafting  validate
                             └───────┴───────┴───────┴───────────┴──────────┴────────┘  (each returns to supervisor)

   supervisor ──▶ await_info      pause: user must answer blocking questions        (interrupt)
   supervisor ──▶ await_approval  pause: user must approve the draft                (interrupt)
   supervisor ──▶ filing          only when human_approval.approved is true
   supervisor ──▶ finalize        ends the run (completed or failed)
```

`SupervisorAgent.route(state)` is a static, deterministic function; its order is fixed:

1. `workflow_status == "failed"` → `finalize`.
2. The first pipeline stage with no result yet: `intake → evidence → policy → rights → eligibility → drafting`.
   After intake, if any missing-information item is `blocking`, route to `await_info` instead of spending effort on research.
3. Draft exists but no validation → `validate`.
4. Validated but no decision → `await_approval`.
5. Approved and no filing package → `filing`.
6. Otherwise → `finalize`.

Because routing is a function of the stored state, the same state always routes the same way, which is what makes
checkpointed resume reliable.

## The agents

| # | Agent | Responsibility | Decides with | Critical |
|---|---|---|---|---|
| 1 | **Intake** | Structure the complaint (category, chronology, desired outcome); list missing information as `blocking` or `recommended` | Rules for what is blocking; LLM only helps classify and phrase | yes |
| 2 | **Evidence intelligence** | Read each uploaded document; extract amounts, dates, order references, companies; link documents to claims; flag inconsistencies and missing evidence | **Deterministic regex extractors**, not the LLM | no |
| 3 | **Policy research** | Search the company's own refund / return / warranty / terms pages; keep the source URL and timestamp | Search provider; the LLM selects and summarises | no |
| 4 | **Consumer rights research** | Point to provisions that *may* be relevant | **Curated knowledge base** only; the LLM can pick entries, never invent them | no |
| 5 | **Eligibility and routing** | Recommend company support → NCH → e-Jagriti; prerequisites, indicative limitation date, likely forum | **Pure functions in `app/rules/eligibility.py`**; the LLM only explains | yes |
| 6 | **Complaint drafting** | Draft one of five letter types from facts that trace to the user's records, then validate it | Templates plus LLM narrative; **deterministic validator** | yes |
| 7 | **Filing and tracking** | Prepare step-by-step guidance for the chosen channel, a checklist, and a follow-up plan | Guidance providers; never submits | yes |
| 8 | **Supervisor** | Route, retry, request information, validate the whole result, pause for approval | `route()` and `validate()` — pure functions | – |

"Critical" means that if the agent fails after all retries the whole run fails; non-critical agents degrade (below).

### Anti-hallucination controls (where they live)

| Risk | Control |
|---|---|
| Invented amounts, dates, references | Evidence facts come from regex extractors. The draft validator rejects any amount, date or "Section/Rule N" in the draft that is not traceable to the inputs or the knowledge base. A draft with unsupported legal references gets status `fail` and **cannot be approved**. |
| Invented law | `ConsumerRightsAgent` can only cite ids in `app/rules/knowledge_base.py`; unknown ids returned by the model are dropped. Every entry has `verified = False` and surfaces as `needs_verification`. |
| Invented policy text | Each policy excerpt must be a substring of the retrieved source text; otherwise it is replaced with real source text and a note is added. |
| LLM changes the route | `EligibilityRoutingAgent` computes the channel with `recommend_channel(...)` first; the model receives it and may only write the explanation. A test uses a "rogue" model that recommends e-Jagriti and asserts it is ignored. |
| Mock data mistaken for real | Mock output is `simulated`: titles are prefixed `[SIMULATED]`, results set `is_simulated`, the UI shows a persistent banner and badges, and the validator adds a warning to every draft built on simulated data. |

## Channel rules (`app/rules/eligibility.py`)

`recommend_channel(prior_contact_date, nch_submitted_on, nch_resolved, today)`:

| Situation | Recommendation |
|---|---|
| No prior contact with the company, or contacted fewer than 7 days ago | Company customer support |
| Company contacted 7 or more days ago and unresolved, NCH not yet used | National Consumer Helpline (NCH) |
| NCH grievance submitted fewer than 30 days ago and unresolved | Stay with NCH: follow up on the existing docket |
| NCH grievance submitted 30 or more days ago and unresolved | e-Jagriti (consumer commission) |

The 7-day and 30-day waits are **product heuristics**, not statutory deadlines. The statutory-looking figures (2-year
limitation, 50 lakh / 2 crore pecuniary limits) are included but every one is flagged `needs_verification`, and
`limitation_status` is `possibly_expired` with a "speak to a legal professional" step when the indicative date has
passed. The app never states a legal deadline as settled fact.

## Human checkpoints

Both use LangGraph's native `interrupt()` and are resumed with `Command(resume=...)`.

* **`await_info`** — shown in the UI as a form built from the missing-information items. `POST .../investigation/answers`
  merges the answers into the complaint and resumes. Blocking items must be answered; recommended ones may be skipped.
* **`await_approval`** — the draft is ready. Nothing is filed. `POST .../approve-draft` records the approval and resumes
  into `filing`. The server refuses (HTTP 409) unless the run is in `awaiting_approval`, so a second approval is rejected, and
  refuses (HTTP 422) a draft whose `validation_status` is `fail`. Edited drafts are re-validated when saved, so an edit
  that introduces an unsupported figure or legal reference becomes `fail` and cannot be approved until fixed.

A node containing `interrupt()` re-runs from its top when resumed, so those nodes perform **no side effects before the
call**; pause events are recorded by the runner instead.

## Retries, degradation and failure

* Each agent gets `MAX_AGENT_ATTEMPTS = 3` tries (1 + 2 retries) with a backoff of `0.5 s × attempt`.
  Each attempt writes an `agent_executions` row and an `agent_retrying` event.
* **Non-critical agent exhausted** (evidence, policy, rights): the agent's `fallback()` produces an explicit empty
  result, an `agent_degraded` event is recorded, and the run continues. The supervisor's validation then reports the
  gap (for example "no policy found") instead of hiding it.
* **Critical agent exhausted**: `workflow_status = "failed"`, `error_message` is stored, `workflow_failed` is emitted.
  The user can press *Resume* (`POST .../investigation/resume`), which re-runs only the failed agent from the saved
  checkpoint without repeating earlier agents (up to `MAX_RESUMES = 5` times), or *Try again*, which starts a **new**
  investigation. Starting while one is `pending` or `running` is rejected with 409; starting while one is paused
  cancels the paused run.
* **Draft fails validation**: the supervisor regenerates up to `MAX_REGENERATIONS = 2` times
  (`supervisor_regenerating`), then pauses with the failing draft clearly marked; it still cannot be approved.
* **Process restarts.** With `TASK_RUNNER=background` (default) or `inline` the graph runs inside the API process, so a
  killed process cannot finish its run. On startup the API marks any investigation still `pending` / `running` as
  `failed` ("interrupted by a server restart") and returns the complaint to `draft`, so the user can start again instead
  of being blocked by a run that no longer exists. Paused runs are left alone: their state is in the checkpoint. This
  recovery is skipped for `TASK_RUNNER=celery`, where a separate worker owns the run. Run **one** API process with the
  background runner (several would each fail the others' live runs on boot), or use Celery.
* **Celery.** Tasks are acknowledged when received (at-most-once). Redelivery after a crash would re-execute a run that
  already partly happened, so it is deliberately off. Instead, each time a worker starts it fails runs with no activity
  for `CELERY_STALE_RUN_SECONDS` (default 900) -- an agent step updates the row, so a live run is never stale -- and the
  user presses *Try again*. If the broker is unreachable when a run is started, the run is failed immediately and the API
  answers 502 rather than leaving it `pending`. Both behaviours are tested; the worker-crash case was also reproduced
  against a real Redis and worker (see `DOCKER_VALIDATION.md`).
* Recursion is capped (`recursion_limit = 80`) so a routing bug cannot loop forever.

## State, checkpoints and resume

## Parallel execution, cancellation, validation and tool calling

* **Parallel research.** After intake the supervisor fans out to `evidence`, `policy` and `rights` at once
  (`route_many`, a conditional edge returning several node names; LangGraph runs them in one superstep). They write
  disjoint state fields, and the reducers (`append_or_reset`, `last_status`, `operator.add`) make concurrent writes safe.
  `rights` no longer needs the policy result. A test proves real overlap from execution timestamps. A failure in one
  branch does not discard the others.
* **Cancellation** (`POST .../investigation/cancel`). A paused run (`needs_info`, `awaiting_approval`) is cancelled
  immediately. A running run records `cancel_requested_at` and stops **cooperatively** at the next supervisor boundary
  or agent retry; an agent call already in flight is not interrupted. The complaint returns to `draft`.
* **Resume.** `continue` (graph invoked with no input, after a crash) and `retry` (a failed critical agent is re-queued
  through `update_state(as_node="supervisor")` with its attempt counter reset). Dangling `agent_executions` rows from the
  interrupted run are closed first.
* **State validation** (`workflows/validation.py`). The supervisor validates the state before each routing decision
  (ids, facts, result models, draft, attempt range); an invalid or corrupted checkpoint fails the run with a readable
  message instead of routing on bad data. Resume replies from the human checkpoints are validated too.
* **Tool calling.** `LLMProvider.complete_with_tools` is implemented for Claude (Messages API tool use) and Qwen
  (OpenAI function calling) with a budgeted loop and a forced final `submit_result`. The policy agent can use it to
  choose a few extra search queries (`POLICY_AGENT_TOOLS=true`, off by default; `POLICY_MAX_EXTRA_SEARCHES`).
  The model only picks queries: results go through the same source classification and verbatim-excerpt grounding as
  every other search, tool output is treated as untrusted, and a failure is a warning, never fatal.
  Not exercised against a live model.

## State, checkpoints and resume

* `thread_id` is the investigation id. LangGraph checkpoints every step to the configured backend:
  `CHECKPOINT_BACKEND=sqlite` (default, file under `STORAGE_DIR`), `postgres`, or `memory` (tests).
* State holds JSON-only values (dicts, lists, strings, numbers). Reducers: `attempts` merges, `failed_agents`,
  `errors` and `execution_logs` append.
* The latest results are mirrored into the `investigations` table so the UI can render without touching the checkpoint,
  and a user can close the tab and return later. A test restarts the in-process runtime mid-pause and resumes.
* The checkpointer and compiled graph are built **at application start** (`init_workflow_runtime`, also on each Celery
  worker). The PostgreSQL checkpointer creates its schema with `CREATE INDEX CONCURRENTLY`, which waits for every older
  open transaction; building it lazily inside a request that already holds a transaction deadlocks. This was found by
  running the suite against PostgreSQL.

## Events (what the UI polls)

Every step writes an `investigation_events` row with an increasing integer `id`. The frontend calls
`GET /complaints/{id}/investigation/events?after=<last id>` and appends new rows; there are **no client-side timers
that simulate progress**. Event types:

`workflow_started`, `workflow_resumed`, `supervisor_routed`, `agent_started`, `agent_completed`, `agent_retrying`, `agent_failed`,
`agent_degraded`, `supervisor_regenerating`, `validation_completed`, `workflow_paused`, `workflow_completed`,
`workflow_failed`, `cancel_requested`, `workflow_cancelled` (user cancel, or a paused run superseded by a new investigation).

## Draft types

`company_complaint`, `nch_grievance`, `escalation_letter`, `follow_up`, `commission_prep`. Each draft stores its
`references` (evidence lines, policy sources with status, provisions with `kb_id`), its `validation_status`
(`pass` / `warn` / `fail`) and `validation_warnings`. User edits create a **new version** that is re-validated with the
same checks; the history is kept.

`commission_prep` is explicitly *preparation notes*, not a legal filing, and says to review them with a legal
professional before using e-Jagriti.

## Running agents in isolation

Every agent is a plain object with typed input and output (`app/agents/schemas.py`) and a `describe()` method. They can
be called directly in tests without the graph, which is how `tests/test_agents.py` exercises them:

```python
out = IntakeAgent().run(IntakeInput(facts=facts), AgentContext(llm=MockLLMProvider(), ...))
```

The mock LLM dispatches on a `task` name and accepts `fail_first={"policy": 2}` to simulate transient failures, which
is how the retry and degradation tests work.
