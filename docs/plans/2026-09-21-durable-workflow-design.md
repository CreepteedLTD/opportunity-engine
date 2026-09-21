# Durable workflow engine — design

Date: 2026-09-21. Status: accepted, not yet implemented.

## Why

The pipeline today is one blocking function guarded by a global advisory lock: one
collection at a time, no parallelism, no retries, and a crash leaves a `running` row that
the next run reconciles. Everything above collection (observations, opportunities,
research) is unbuilt.

The goal is not only a working pipeline. It is to solve, in our own code, the problems a
workflow framework hides: crash recovery, idempotency, leases, retries, timeouts, budget
control. LangGraph is deferred to the research agent's inner loop, so the two approaches
can be compared from experience.

Rejected alternatives:

- **Replayed workflow (Temporal/DBOS style).** Teaches deterministic replay, but forces
  determinism outside steps and makes fan-out awkward.
- **Plain task queue.** Simplest, but gives no run-level view of progress or failure.

## Processes

- `api` — unchanged, plus run and task views.
- `worker` — replaces the `collector` service; runs with one or more replicas. Each
  replica loops over three jobs:
  - **schedule** — create the next daily run when due;
  - **claim** — take a pending task, run it, complete it;
  - **advance** — move a run to the next stage when the current stage is finished.

Any replica may do any job. Correctness comes from database constraints and row locks,
never from "only one process runs this".

## Data model

```
runs      id, workflow, key UNIQUE, stage, status, params,
          budget_usd, spent_usd, created_at, finished_at

tasks     id, run_id, kind, key UNIQUE, status, attempts, max_attempts,
          run_after, lease_owner, lease_expires_at, timeout_s,
          input, output, last_error, created_at, finished_at

llm_calls id, task_id, step_key UNIQUE, provider, model, prompt_version,
          output, tokens_in, tokens_out, cost_usd, latency_ms, status, error
```

Run status: `running`, `succeeded`, `partial`, `failed`, `cancelled`.
Task status: `pending`, `running`, `succeeded`, `dead`, `cancelled`.

Keys carry the idempotency:

| Key | Guarantee |
| --- | --- |
| `daily:2026-09-21T12:00Z` | one run per schedule slot, across workers and restarts |
| `collect:{run_id}:{source}` | one collection per source per run |
| `extract:{raw_item_id}:{prompt_version}` | one extraction per item per prompt version, whichever run found it; a new prompt version re-extracts automatically |
| `extract:{raw_item_id}:{prompt_version}:call` | a retried task reuses its earlier successful model call for free |

Changes to existing tables:

- `source_snapshots` gains a unique `task_id`. Today a retried collection would append a
  duplicate snapshot.
- `observations` gains `prompt_version` and `llm_call_id`, with a unique
  `(raw_item_id, prompt_version, ordinal)`.
- `collection_runs`, `execute_run` and the advisory lock are removed. Existing rows stay
  readable as history.

Collectors and ingestion are reused unchanged.

## Execution

**Claim.** One statement selects a task that is pending and due, or whose lease has
expired, with `FOR UPDATE SKIP LOCKED`, then marks it `running`, stamps the owner and
lease, and increments `attempts`. Expired leases return to work without a separate reaper.
Counting the attempt at claim time means a task that kills its worker still reaches the
attempt limit instead of looping forever.

**Heartbeat.** The owner extends its lease every ~20s, conditional on still owning the
task. No rows updated means ownership was lost, and the handler is cancelled.

**Complete.** The handler's database writes and the `succeeded` mark share one
transaction, which first rechecks ownership. Database effects therefore happen exactly
once even though a task may execute more than once. HTTP fetches are harmless to repeat;
model calls are deduplicated through `llm_calls`.

**Timeouts.** Per kind: 45s for collection, 120s for extraction. A timeout is a failed
attempt.

**Retries.**

- Retryable (network, 5xx, 429, timeout): back to `pending`, `run_after` delayed by
  exponential backoff with jitter (≈30s, 2m, 8m); `Retry-After` is honored.
- Permanent (4xx, invalid input, model output still invalid after one repair): `dead`.
- Attempts exhausted: `dead`, keeping `last_error`. A dead task does not block its run;
  the stage completes and the run is `partial`.

**Shutdown.** SIGTERM stops claiming, finishes running tasks within the grace period, and
otherwise lets leases expire.

**Concurrency.** Four async slots per worker. Per-provider rate limits are deferred.

## The daily workflow

Stages are plain Python functions that create tasks:

```
collecting -> one collect task per enabled, implemented discovery source
extracting -> one extract task per unextracted raw item, newest first, capped at 25
done
```

Extraction reads a backlog — any raw item without a successful extraction for the current
prompt version — so items left by a failed or budget-limited run are picked up by the next
run.

**Advancing.** When a task finishes, the worker locks the run row and checks for pending
or running tasks in the current stage. If none remain, it creates the next stage's tasks
and moves `stage` forward in the same transaction. A stage that creates no tasks advances
again immediately. The periodic tick repeats this check for all active runs, covering a
worker that dies between completing a task and advancing. The row lock plus
`ON CONFLICT DO NOTHING` on task keys make advancing safe to race and safe to repeat.

**Scheduling.** The tick floors the current time to its slot (every six hours) and inserts
`daily:{slot}` with `ON CONFLICT DO NOTHING`. Missed slots are not replayed, matching
current behavior. Manual runs use `manual:{uuid}` and return immediately; the UI polls.

**Budget.** Each run holds `budget_usd`, by default the daily cap divided by runs per day
($1 / 4 = $0.25). Before a model call the task reserves an estimate atomically:

```sql
UPDATE runs SET spent_usd = spent_usd + :est
WHERE id = :id AND spent_usd + :est <= budget_usd
```

The reservation is corrected to the actual cost afterwards. A failed reservation cancels
the remaining extract tasks with reason `budget_exhausted`, leaving their items in the
backlog. A global daily check over `llm_calls` is the safety net; it can overshoot by at
most one call per active slot.

**API.** `GET /api/runs`, `GET /api/runs/{id}` (tasks, attempts, errors),
`POST /api/runs`, `POST /api/tasks/{id}/retry`. The run history dialog shows runs and
tasks.

## LLM layer

OpenRouter and Ollama both speak the OpenAI-compatible chat API, so one `httpx` client
serves both; only base URL and key differ. No vendor SDK.

```
llm.complete(step_key, purpose, prompt_version, messages, schema) -> validated model
```

- **Routing** is configuration: `LLM_ROUTE_EXTRACT=openrouter:<cheap model>`, overridden
  locally with `ollama:qwen2.5:7b`. Code never names a model.
- **Structured output** sends the Pydantic schema as JSON schema (`response_format` on
  OpenRouter, `format` on Ollama) and validates the reply. One repair call carries the
  validation error back; a second failure is permanent.
- **Cache** — a stored success for `step_key` is returned without a call.
- **Cost** comes from reported usage, or a per-model price table in config. Ollama is $0.
  Every call is recorded with model, prompt version, tokens, cost, latency and error.
- **Prompts are files**: `prompts/observation_extractor_v1.md`; the filename is the
  version.

## Extraction task

Input is the raw item's title, content, source and metadata. Output is 0–3 observations
with type, summary, `why_interesting`, the five scores and an `evidence_quote`. An empty
list is a valid answer.

A grounding check in plain code requires `evidence_quote` to appear in the item's title or
content after normalizing whitespace and case. Failing observations are dropped and
counted as `ungrounded` in the task output — the first hallucination metric, with no judge
model.

Inserting observations, marking the raw item `processed` and completing the task share one
transaction.

Known limitation: chart entries and trend keywords carry little text, so most will yield
nothing. That is honest output; the later investigate step exists to enrich them.

## Testing

- **Unit:** backoff, error classification, grounding check, cost calculation, schema
  validation and repair, route parsing.
- **Engine, against Postgres:** two workers race one task; expired lease is reclaimed and
  `attempts` rises; a stalled owner's completion is fenced out and rolled back; retries
  land at the right `run_after` and die at the limit; simultaneous completion of a stage's
  last two tasks advances the run once; two ticks create one run; concurrent reservations
  never exceed the budget.
- **Crash test** (the proof): start a run, `kill -9` the worker mid-stage, restart, assert
  the run finishes with no duplicate raw items, snapshots or observations and no repeated
  model call. Kept as a script.
- **LLM:** a fake provider replaying recorded responses. No live calls in tests.
- **Evals:** ~50 labeled real items (including "nothing here" cases). Metrics: signals
  found, signals invented, grounding failure rate, cost per item. Run with
  `--route ollama:...` at $0, baseline recorded, re-run on every prompt or model change,
  CI later.

## Rollout

1. Engine with collection only, verified against existing sources at $0.
2. Remove the advisory lock, `execute_run` and the collector service.
3. LLM layer with Ollama only; no cloud key.
4. Label the eval set; record the baseline.
5. Enable OpenRouter for scheduled runs behind the budget cap.
