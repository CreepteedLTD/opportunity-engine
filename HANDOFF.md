# Opportunity Discovery System — handoff

Saved 2026-09-18. Read PLAN.md, this file, README.md, and VERIFICATION.md before continuing.

## Goal and authorization
Build the evidence-backed opportunity discovery system from the referenced ChatGPT
conversation “Breaking out of poverty” (6aa2c2cf-3fe8-83ed-804d-8b111ce60ccc).
Initial request was Phase 1 only. The user subsequently authorized incremental
continuation, collectors, and a UI (explicitly chose UI over MCP). Most recent
request: replace the original discovery source strategy and save the updated plan.
PLAN.md is now authoritative. Focus on attention, money, behavior, distribution,
and market changes through the twelve revised source families and five hunters.
Catalog alignment is implemented. Runtime defaults select twelve discovery families (Google Trends and Apple charts
implemented, ten planned); eight legacy adapters require a nonempty research_context. Public Google Trends RSS and Apple top-free JSON feeds verified.
Do not restart or recreate the existing project/data. Do not add scheduled or paid
LLM runs without making their configuration and costs concrete. No API keys used yet.

## Project
Absolute path:
/Users/pashaverdi/Documents/Codex/2026-09-17/referenced-chatgpt-conversation-this-is-an/outputs/opportunity-engine

Local Git repository on main, all implementation files currently untracked; no commits
or remote configured by this task. The code is saved on disk. No MCP server built.

## Implemented
- Python 3.12, FastAPI, SQLAlchemy 2, PostgreSQL 16, Alembic, Pydantic settings,
  JSON logs, health/readiness, Docker Compose, uv.lock, pytest and Ruff.
- Tables: sources, source_queries, raw_items, observations. Initial reversible
  migration 7a43ea533227; no later migrations needed yet.
- Async collector protocol, validated time windows, HTML-to-text and URL
  normalization, SHA-256 hashes, PostgreSQL ON CONFLICT deduplication.
- HN official API: top/new/show defaults, optional ask, bounded candidate requests.
- RSS/Atom: TechCrunch, The Verge, Ars Technica, OpenAI News, Google DeepMind, Google AI.
- GitHub release API: watchlist ollama/ollama, huggingface/transformers,
  browser-use/browser-use. One page of 30 releases per repository, round-robin
  result selection, partial failure handling. This is NOT GitHub Trending.
- Manual CLI: python -m app.jobs.collect seed-sources / collect.
- Browser inbox at http://localhost:8000: source filters/counts, search,
  pagination, details and original-source links. Plain HTML/CSS/JS served by FastAPI.
- APIs: GET /api/sources, /api/items, /api/items/{uuid}; PATCH /api/sources/{uuid}.
- Manage sources dialog: persisted enable/pause controls, item counts, last checked time.
  PATCH accepts a strict enabled boolean only and requires X-Requested-With: OpportunityEngine.
- Registry in app/collectors/registry.py; catalog in app/sources/catalog.py.

## Running state and data
Compose project MUST be opportunity-phase1 to access existing collected data.
API and PostgreSQL were left running at the end of the latest implementation turn.
Database is in named Docker volume opportunity-phase1_postgres_data, not a repo file.
Never delete that volume to reset tests. Tests use temporary isolated schemas.

Last verified evidence: 23 raw items across 8 legacy sources; catalog now has
20 entries (12 planned discovery + 8 implemented research-only):
HN 4; TechCrunch 2; Verge 2; Ars 2; OpenAI 5; DeepMind 1; Google AI 5; GitHub Releases 2.
GitHub items are recent Ollama releases. Other watchlist repositories had no release
in the seven-day window. There are no extracted observations/opportunities yet.

## Useful commands (from project root)
```sh
docker compose -p opportunity-phase1 up --build -d api
docker compose -p opportunity-phase1 --profile test run --build --rm test
docker compose -p opportunity-phase1 exec -T api python -m app.jobs.collect seed-sources
docker compose -p opportunity-phase1 exec -T api python -m app.jobs.collect collect --sources openai deepmind google-ai github-releases --research-context "Selected capability research" --hours 168 --limit 5
.venv/bin/ruff check .
.venv/bin/ruff format --check .
```
Normal compose commands without -p select a different stack and may show an empty DB
or conflict on ports. Stop with down WITHOUT -v only if necessary; user uses live UI.
Host .venv uses Python installed in /tmp/opportunity-python; Docker is the more durable
runtime if that temporary interpreter disappears. uv cache override used:
UV_CACHE_DIR=/tmp/opportunity-uv-cache UV_PYTHON_INSTALL_DIR=/tmp/opportunity-python.
Docker/network access has needed tool escalation in this environment.

## Validation and caveats
56 tests passed in Docker with PostgreSQL, lint/format passed. Two upstream
Starlette/httpx/AnyIO deprecation warnings remain. UI browser-verified including source pause/re-enable in this increment; original
flags restored and all 23 items retained.
Live Ollama's 100-release payload exceeded the 2 MB response cap; fixed by requesting
30. Keep request and download bounds. Existing global URL/content hash uniqueness
retains first evidence and doesn't merge cross-source attribution or refresh scores.
GitHub release Markdown stays inert plain text in UI; no unsafe HTML rendering.
Source seeding preserves existing flags. SourceQuery rows are not yet populated.
No authentication; Compose binds to localhost. Collect now & run history is implemented; Refresh
inbox still only reloads saved rows. No scheduler, LLM provider, prompts, budgets, or MCP.

## Remaining roadmap — revised source strategy
- Catalog/default selection alignment is done; planned sources are disabled and
  cannot be enabled through the API. Manage sources displays purpose/availability.
  Validate access and implement the first bounded attention/chart adapter next.
- Revised families: Google Trends; TikTok trends/Creative Center; YouTube; Apple
  App Store charts; Google Play charts; Product Hunt; Indie Hackers/founder revenue
  stories; Acquire/business-sale marketplaces; Meta Ads Library/advertising signals;
  Upwork/freelance marketplaces; selective Reddit; selected market/platform change
  news and search. Access methods and availability still need validation.
- Hunter purposes: Attention, Money, New Business, Change, Weirdness.
- Monitor bounded high-signal surfaces first, select entities second, investigate
  individual products/reviews/communities/pricing only afterward. No broad crawling.
- Add comparable historical snapshots and explicit source coverage states.
- Collection run history and bounded manual collection UI remain planned.
- Then evidence-backed observation extraction, prompt versions, LLM usage/budgets,
  semantic evidence links, opportunity generation, research, feedback, scoring,
  strategy history, scheduling, and weekly shortlists. Empty findings are valid.

Current eight collectors and 23 raw items are legacy implementation, not coverage
of the revised v1 source set. Runtime defaults are aligned; existing flags and evidence are preserved.
Default runs collect enabled Google Trends/Apple sources and explicitly skip ten planned adapters.
Snapshot table/history UI and two attention adapters implemented; see README.
Next: improve collection run visibility/manual controls or validate another source.

The original plan was recovered from the linked conversation and saved as PLAN.md
with its source section and conflicting schedules/examples replaced. The retrieved
original ends after Phase 1; PLAN.md labels its new continuation as proposed.
The user prefers short updates and action.


## Attention collector increment
- Migration 94bf12a7c001 adds source_snapshots (country/surface/capture time/JSON evidence).
- Google Trends RSS and Apple overall top-free feed: one request each, cap50, country
  default US via --country. Current snapshots, not historical --hours backfill.
- Snapshots persist despite raw-item deduplication; /api/snapshots and Trend & chart
  history show matching-scope Apple rank differences and honest missing baselines.
- No Google search-growth calculation, no review crawling, no LLM analysis.
- Reseeding updates catalog-owned collection_method without changing enabled flags.

Latest live state: 43 raw items (23 legacy + 10 Google Trends + 10 Apple apps), two
US limit10 snapshots. Both new collectors explicitly enabled. Runtime app rebuilt
and additive migration applied. Browser history dialog verified with no earlier
baseline; 56 tests pass. Other ten discovery sources remain planned/disabled.


## Manual run controls (latest increment)
- Migration b807caa01002 adds collection_runs. UI + CLI share tracked execution.
- POST/GET /api/collection-runs; POST is blocking in a worker thread, discovery-only,
  1–2 sources, country, limit1–50. Per-source timeout45s; generic failure reasons.
- Global PostgreSQL session advisory lock on a dedicated retained connection rejects
  overlap. Next accepted run reconciles stale running rows to interrupted.
- CLI JSON is now a run object with results. Existing callers expecting a list must adapt.
- Evidence commits precede per-source result commits; interrupted summary may be incomplete.
- No schedule, queue, automatic whole-run retry, or paid calls.

Latest verification: 60 tests passed. Live UI collection completed with one new Google
trend, nine Google duplicates and ten Apple duplicates, no errors. Current totals:
44 raw items, four snapshots, one tracked run. Browser assets now use version query
collection-runs-1; bump it after future static changes to avoid cached old handlers.
Collection controls and persisted history are complete; next work can expand reliable
source coverage or build observation extraction with explicit budgets/provider setup.

## Automatic collection — latest direction
User clarified the UI is for monitoring; manual controls were not a requirement,
but explicitly asked to keep them since built. Routine collection now uses a
separate Compose collector service. Config: COLLECTION_INTERVAL_HOURS=6,
COLLECTION_COUNTRY=US, COLLECTION_LIMIT=10. Tick every60s, due check under shared
DB lock, persisted scheduled start time; no restart duplicate or missed-run replay.
Only implemented discovery sources; respects pause flags. Run trigger scheduled.
Start api AND collector (or full stack) in future deployments. No new migration.
Local Docker/machine must be running. Manual runs don't postpone the schedule.

Automatic worker verified live: first scheduled run completed 2026-09-18 16:38 UTC.
61 tests passed. api and collector services left running. Next due about22:38 UTC
if Docker/machine stay active. History API includes scheduled trigger and outcomes.

## Product Hunt increment
- Public Atom /feed verified and enabled in catalog; RSSCollector recent_updates
  option selects updated timestamps, preserving feed_published/feed_updated metadata.
- New Business product listings only; no product link follow-up or popularity/revenue inference.
- Shared implemented_discovery_keys drives worker and UI POST defaults (three sources).
- API accepts max12 implemented keys; collector stop grace180s accommodates three sources.
- Product Hunt global, charts/trends country-specific; nine discovery adapters still planned.
- UI assets bumped to product-hunt-1; details display feed dates/evidence limitations.

Product Hunt live verification: enabled,10 listings inserted,0 errors;54 raw items
now saved.63 tests pass. api + collector running, next scheduled cycle includes
Google Trends, Apple charts and Product Hunt. No migration or paid/API-key setup.

## Founder-story increment
- Indie Hackers feed.xml returned HTML; actual collector uses homepage only.
- First .featured section, .story__text-link titles/summaries, money-text filter.
  No article/comment/profile/paid-content crawling. One capped request; max50 candidates.
- Reported claims only; date is collection time (publication unknown) explained in detail.
- Layout missing/empty => FetchError. Existing URL/content dedupe preserves first evidence.
- founder-stories catalog HTML adapter joins shared scheduled/manual discovery defaults.
- Four implemented discovery families, eight planned. UI asset version founder-stories-1.
- stop grace240s for four bounded source checks. No schema change.

Founder-story live check complete:6 inserted,0 errors;60 raw items saved total.
66 tests passed. Source enabled for automatic six-hour cycles; eight discovery
families remain planned. No generated observations/opportunities yet.

## Initial Change Hunter coverage
- market-changes now maps to Shopify's advertised official changelog RSS /feed.
- rules in app/collectors/changes.py require topic+change within title/sentence,
  exclude cosmetic/outage posts. Matching evidence/version/scope saved as metadata.
- Raw candidates only, not observations. Partial Shopify-only family coverage;
  broad market/news/regulatory search remains planned.
- One request, max100 recent candidates, max50 final items,48h scheduled window.
- Five implemented discovery families,seven planned; asset version commerce-changes-1.
- Worker grace300s handles five bounded source checks; no schema changes.

Change collector live check complete:0 qualifying last48h entries,0 errors;60 raw
items retained.76 tests pass. Source enabled for automatic cycles. Seven families
remain planned; broad regulatory/market search remains unimplemented too.


## Source access visibility (2026-09-18)

Source coverage now exposes access notes in the API and Manage sources view, with
a dynamic implemented/enabled discovery count. Five families have limited collectors;
seven remain planned. A bounded Google Play US Productivity HTML check returned
empty ranked placeholders, not ranked app identities. One Bing RSS targeted Reddit
query returned unrelated results; neither probe was ingested. Bing RSS also carries
restrictive reuse terms, so it is not adopted as a discovery provider. These checks
do not establish that other access methods are unavailable. Next source work needs
a validated ranked Google Play surface or suitable targeted-search provider.
No new collector, schema migration, paid calls, or generated observations in this increment.

Coverage visibility verified:77 tests pass; Ruff and JavaScript syntax checks pass.
Fixed a flaky redaction test that matched HTTP status digits inside random run IDs;
assertion now checks result details. Live API confirms12 discovery families,5
implemented and enabled,all with access notes. API and collector restarted successfully.


## Durable workflow engine (2026-09-21)

Project copied to /Users/pashaverdi/work/opportunity-engine and put under git:
baseline, design, engine. The copy runs on its own Compose project (`opportunity-engine`,
API 8001, PostgreSQL 5433) so the original `opportunity-phase1` stack and its data are
untouched. The copy started with an empty database and has collected its own items.

Replaced the single global advisory lock with a Postgres task queue: `runs` and `tasks`
(migration c1d2e3f40001), leases with heartbeats and fencing, retry backoff, per-task
timeouts, stage advance and slot scheduling. `app/orchestration/` holds queue, workflow,
worker, daily workflow and the worker service; `app/api/runs.py` replaces the old
collection endpoints. Removed: app/services/collection_runs.py, app/api/collection.py,
app/jobs/schedule.py and the `collector` service. `persist_result` no longer commits;
callers commit so evidence and task result land together.

Verified: 107 tests pass; Ruff clean. Live run through the worker collected 36 items
across five sources with no errors. `scripts/crash_test.sh` kills the worker while a task
is running: the task is re-claimed after its lease expires, finishes on attempt 2, the run
succeeds and no evidence is duplicated.

Next, per the design: LLM layer (OpenRouter plus local Ollama, structured output, cached
calls keyed by step, cost recorded per call, per-run budget), then the extraction stage
with a grounding check, then a labeled eval set. No LLM code, keys or paid calls yet.


## LLM layer and observation extraction (2026-09-24)

`app/llm/` holds one OpenAI-compatible provider (OpenRouter and Ollama) and a gateway
that caches by step key, validates structured output with one repair attempt, reserves
and settles the run budget, and records every call in `llm_calls`. `app/orchestration/
extract.py` adds the `extracting` stage: backlog selection per prompt version, the
versioned prompt file, the substring grounding check, and observations written with
their prompt version and originating call.

Live check with Ollama `llama3.2` through the worker: 5 items extracted, 4 observations
kept, 1 dropped as ungrounded, about 350 prompt tokens and 1.5s per call, $0 spent.
Quality is weak at this model size — several observations only restate a Product Hunt
title, and one quoted the word "Discussion" — which is the argument for the eval set
before routing to a paid model. 124 tests pass; Ruff clean. No OpenRouter key is
configured yet, so nothing has cost money.

The host venv now uses the uv-managed Python under ~/.local/share/uv/python; the old one
pointed into /tmp and broke when macOS cleaned it. Rebuild with
`uv venv --python ~/.local/share/uv/python/cpython-3.12.13-macos-x86_64-none/bin/python3.12`
then `uv sync` if it happens again.

Next: label ~50 collected items as an eval set (including "nothing here" cases), measure
signals found, signals invented and grounding failures, then decide which model each
purpose routes to.


## Eval set and prompt iteration (2026-09-24)

`evals/dataset.json`: 51 collected items labelled by hand — 8 `observation`
(Indie Hackers revenue stories), 39 `nothing` (Apple chart ranks, Google Trends keywords,
Product Hunt launch lines), 4 `either` (unscored). `app/evals/` runs the dataset through
the extractor and scores invented, recall, ungrounded, restated, cost and latency;
reports are kept in `evals/reports/`. Gateway caching keys on dataset, item, model and
prompt version, so repeating a scored combination is free.

Baseline llama3.2 with v1: invented on 35 of 39 quiet items. v2 (a launch blurb is not a
change) cut it to 14; v3 (a traffic figure or chart rank is not evidence) cut it to 1.
Recall is 5 of 8 for v2 and v3 — the three losses are stories the model did detect but
quoted inaccurately, which the grounding check rejects. Default prompt is now v3, and
runs can override it through `prompt_version` in run params.

Grounding now folds typographic punctuation (curly quotes, dashes, trailing stops) but
never digits, so a changed number still fails.

Next: compare a cheap OpenRouter model against this baseline (needs a key), and treat
input quality as the real limit — chart ranks and keywords carry no evidence, so the
planned follow-up step should investigate selected entities rather than extracting from
one-liners.


## Search layer and the investigate stage (2026-09-24)

`app/search/` adds a provider interface with Brave as the first implementation and a
gateway that budgets, records and caches every query in `web_searches` (migration
f6a7b8c90004). It stays switched off (`SEARCH_PROVIDER=none`) until a key is configured;
nothing calls it yet.

`app/orchestration/investigate.py` adds the middle stage of the plan's staged collection:
selected App Store chart entries are looked up through the public iTunes record, which is
saved as its own raw item so extraction has real text. Bounded to five apps per run, one
request each, once per app. The daily workflow is now collecting → investigating →
extracting.

Live: a manual run completed 5 collect, 5 investigate and 8 extract tasks. Detail records
for Shots, Google, Claude and WhatsApp were saved, and observations now quote real
sentences instead of chart lines.

Bug found and fixed live: the worker crashed every cycle with a KeyError because eval runs
are stored as runs with workflow "eval", which the stage advance did not know. Advance now
only drives workflows it owns, and eval runs close themselves when finished.

Known quality issue for the next eval round: App Store descriptions are marketing copy, so
llama3.2 now quotes promotional claims ("Download the Google app...") as evidence. The
dataset needs app-detail items labelled before comparing models.
