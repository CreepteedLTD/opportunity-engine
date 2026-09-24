# Opportunity Discovery System — Current Implementation

**Plan updated 2026-09-18:** [PLAN.md](PLAN.md) is the authoritative implementation
plan. Its revised v1 strategy monitors attention, money, behavior, distribution, and
market conditions. The eight collectors documented below are the legacy prototype,
not the revised source set. Runtime defaults now select only the twelve revised discovery families. Google Trends RSS and Apple overall top-free charts are implemented; ten
other discovery adapters remain planned. Historical data remains available. Legacy collectors require an
explicit research context.

A small, inspectable foundation for the Opportunity Discovery System. Python 3.12,
FastAPI, PostgreSQL 16, SQLAlchemy 2, Alembic, and Pydantic 2. Dependencies are
resolved in `uv.lock`; no API key or paid service is required.

## Scope

Implemented: application factory and lifecycle, validated environment configuration,
JSON logging, health checks, database sessions, four initial models, a reversible
migration, Docker Compose, source seeding, Hacker News/RSS/GitHub release collectors, and
unit/PostgreSQL integration tests.

Later-phase packages are placeholders. There are no LLM calls, schedules,
opportunity generation, research, or feedback workflows yet.
The browser inbox at `/` lets you browse collected items and enable or pause sources.

## Quick start with Docker

Requires Docker with Compose v2. From this directory:

```sh
cp .env.example .env
docker compose up --build -d
curl http://localhost:8000/health
curl http://localhost:8000/health/ready
```

Open http://localhost:8000/docs for API documentation. Compose waits for PostgreSQL,
runs the migration as a separate one-shot service, and starts the API only after
migration success. PostgreSQL data lives in a named volume. Ports bind to localhost.

```sh
docker compose logs api migrate
docker compose down
```

Stopping services preserves the database volume. `docker compose down -v` deletes
that project's database; use only when deliberately resetting disposable data.
After model/migration changes, run `docker compose up --build -d` again.

## Local development

Install Python 3.12 and [uv](https://docs.astral.sh/uv/), then:

```sh
cp .env.example .env
uv sync --frozen
docker compose up -d db
uv run alembic upgrade head
uv run uvicorn app.main:app --reload
```

Do not run the local server and container API on the same port. Change `API_PORT`
for the container or pass `--port` to uvicorn if needed.

## Configuration

Settings load from environment variables, then `.env`, then development defaults.
Unknown `.env` keys are ignored so Compose variables can share the file. `.env`
is excluded from version control and the image.

| Variable | Default | Purpose |
| --- | --- | --- |
| `APP_NAME` | Opportunity Discovery System | API title (local process) |
| `ENVIRONMENT` | development | development, test, or production |
| `LOG_LEVEL` | INFO | DEBUG, INFO, WARNING, ERROR, CRITICAL |
| `DATABASE_URL` | see `.env.example` | Local SQLAlchemy PostgreSQL/psycopg URL |
| `DB_CONNECT_TIMEOUT` | 3 | Connection timeout, 1–30 seconds |
| `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB` | opportunity | Compose database credentials |
| `POSTGRES_PORT` | 5432 | Local database port |
| `API_PORT` | 8000 | Local container API port |
| `TEST_DATABASE_URL` | unset | Enables PostgreSQL integration tests |

Compose constructs the internal database URL using the `POSTGRES_*` values and
host `db`. For local execution, keep `DATABASE_URL` consistent with those values
and `POSTGRES_PORT`. URL-encode special characters in credentials when constructing
URLs; the example credentials are strictly for local development. Changing
`POSTGRES_*` does not change credentials in an already-initialized volume.

## Health and logging

- `GET /health`: HTTP 200 while the API is running; does not query PostgreSQL.
- `GET /health/ready`: executes `SELECT 1`; HTTP 200 on success, HTTP 503 with a
  generic message on database errors. Connectivity does not establish schema
  currency; the migration service gates Compose startup.
- Logs are JSON with UTC timestamp, level, logger, and message. Database readiness
  errors do not expose SQL or credentials. Access logs are disabled in the Docker
  command. Application logging must not include raw content or credentials.

Database connections are created in the application lifespan and disposed on
shutdown. Sessions close after each request and roll back uncommitted work.
Future write handlers must commit explicitly. Startup never calls `create_all`.

## Repository layout

```text
app/
  api/                  Health routes and Pydantic response schemas
  config.py             Environment settings and validation
  database.py           Engine and request sessions
  logging.py            JSON logging setup
  main.py               Application factory and lifecycle
  models/               Base, Source, SourceQuery, RawItem, Observation
  collectors/ discovery/ llm/ orchestration/ research/
  scoring/ services/ sources/ jobs/   Reserved packages
migrations/             Alembic environment, template, initial revision
tests/                  Unit and real PostgreSQL integration tests
scripts/                Reserved operational scripts directory
docker/Dockerfile       Non-root runtime and test image targets
docker-compose.yml      PostgreSQL, migration, API, optional test service
pyproject.toml          Package and tool configuration
uv.lock                 Resolved dependency versions
.env.example            Local development configuration
```

## Initial database design

- `sources`: source identity, collection configuration, topics, scores, timestamps.
- `source_queries`: reusable queries, counters, weights, and source association.
- `raw_items`: raw evidence, metadata JSONB, processing status, and fetch timestamps.
- `observations`: evidence-linked observations with separate 0–10 scores.

UUID identifiers are generated by the ORM. Timestamps use PostgreSQL timezone-aware
columns. `updated_at` updates on SQLAlchemy writes, not arbitrary raw SQL. JSONB
values should be replaced when edited; in-place mutations are not tracked.

Raw items enforce uniqueness for `(source_id, external_id)`, URL, and content hash.
External IDs may be null. URL and content-hash uniqueness are global; the later
collector layer must canonicalize URLs and compute SHA-256 before inserting.
The collection layer now canonicalizes URLs and hashes normalized body text.
For empty-body link posts, it hashes title plus URL instead. Semantic deduplication
is deferred.
Cross-source attribution and additional observation evidence belong to later phases.
`metadata_` is the Python attribute for the database column `metadata`.

Composite foreign keys ensure a query/raw item/observation cannot claim a different
source from its evidence. Referenced evidence cannot be deleted implicitly. Scores
are checked at the database layer; source scores may be unknown (`NULL`). Source
and observation categories remain strings until later input schemas formalize them.
Opportunity, research, feedback, strategy, and LLM-run tables are deferred.

## Tests and quality checks

```sh
uv run pytest -q
uv run ruff check .
uv run ruff format --check .
```

Without `TEST_DATABASE_URL`, seventeen database tests skip explicitly. For the complete
suite against local PostgreSQL:

```sh
TEST_DATABASE_URL=postgresql+psycopg://opportunity:opportunity@localhost:5432/opportunity uv run pytest -q
```

Or run all tests inside Docker without a host Python installation:

```sh
docker compose --profile test run --build --rm test
```

Database tests use a unique temporary schema per test and clean it up afterward.
Use a development/test database account with CREATE SCHEMA permission. No tests
call external APIs. Tests cover configuration, health success/failure, JSON logs,
model persistence, duplicates, source consistency, missing evidence, score bounds,
migration upgrade/downgrade/upgrade, and Alembic schema drift.

## Migrations

```sh
uv run alembic upgrade head
uv run alembic current
uv run alembic check
uv run alembic revision --autogenerate -m "describe change"
```

Review generated migrations before applying them. Initial revision
`7a43ea533227` explicitly creates the four tables and indexes; it does not import
mutable model definitions. Downgrading to `base` drops these tables and their data.

## Manual collection

After applying migrations, seed the twenty catalog entries once (safe to repeat; existing
settings and disabled flags are preserved):

```sh
uv run python -m app.jobs.collect seed-sources
uv run python -m app.jobs.collect collect --limit 50 --hours 48
uv run python -m app.jobs.collect collect --sources hn --research-context "Selected opportunity research" --hn-modes show ask --limit 20
```

Inside the Compose stack:

```sh
docker compose exec api python -m app.jobs.collect seed-sources
docker compose exec api python -m app.jobs.collect collect --limit 20
```

Legacy research source keys: `hn`, `techcrunch`, `verge`, `ars`, `openai`,
`deepmind`, `google-ai`, `github-releases`. The source catalog in
`app/sources/catalog.py` owns fetch URLs; arbitrary URLs are not accepted from the
command line or API. Existing database `base_url` edits do not change these fetch
addresses. Use Manage sources in the inbox to enable or pause catalog sources. Fetch URLs remain fixed in the catalog.

The collector protocol accepts a time window, queries, topics, and result limit.
HN interprets queries as `top`, `new`, `show`, or `ask`; RSS uses its configured
feed. Topics are reserved context and are not filtered in this phase. HN modes
are round-robin sampled, fetching at most three times the result limit in candidate
items; comments and external article pages are not fetched. Counts and discussion
URLs are preserved in metadata. RSS/Atom bodies come from the feed itself.

Defaults: 48-hour window, 50 results per source; hard CLI bounds are 1–168 hours
and 1–200 results. Undated/old/future feed entries are skipped. Individual invalid
entries are counted as errors without discarding good entries. Feed-level failures
leave the source unchanged, and other selected sources continue. Requests have a
10-second timeout, at most three attempts for transport errors/429/5xx, five redirects,
and a 2 MB decoded response limit. There is no scheduler or automatic recurring run.

Each command prints JSON totals: fetched (normalized eligible items), inserted,
duplicates, skipped, errors, and disabled. Exit status 1 means at least one source
had errors, including partial successes. Per-source inserts and `last_checked_at`
commit together. `last_checked_at` records completed checks, including partial runs;
a failed whole-source fetch does not advance it. Concurrent insert conflicts are
handled by PostgreSQL `ON CONFLICT DO NOTHING` without aborting the batch.

URL normalization removes fragments and known tracking parameters, lowercases
scheme/host and removes default ports. It preserves path case, trailing slashes,
meaningful query ordering, and HTTP vs HTTPS. Global URL/body-hash deduplication
retains the first item and does not refresh scores or create cross-source evidence
links yet. Seeding does not populate SourceQuery rows; HN mode selection is manual.

## Next steps (not implemented)

Validate access for the revised twelve source families in PLAN.md.
Add bounded adapters, comparable snapshots, collection run history, and a manual
collection button as separate increments.
Then implement structured observation extraction with prompt versioning, persisted
LLM usage, and explicit budgets before enabling paid model calls. Semantic evidence
merging, scheduling, research, and opportunity workflows remain later phases.

## References

The application lifecycle follows [FastAPI lifespan documentation](https://fastapi.tiangolo.com/advanced/events/).
Migration metadata and drift checking follow [Alembic autogeneration documentation](https://alembic.sqlalchemy.org/en/latest/autogenerate.html).

Collectors follow the [official HN API](https://github.com/HackerNews/API) and
[feedparser documentation](https://feedparser.readthedocs.io/en/latest/).

## Browser inbox

To open the existing collected data:

```sh
docker compose -p opportunity-phase1 up --build -d api
```

Visit http://localhost:8000. The inbox provides source counts, source filtering,
case-insensitive title/body search, pagination, and collected-text detail dialogs.
Click an item title for details, or “Open source” for the original article. Some
feeds only include excerpts; the UI displays only the text actually collected.
“Refresh inbox” reloads saved data; it does not run collectors.

Read-only endpoints: `GET /api/sources`, `GET /api/items`, and
`GET /api/items/{id}`. The list accepts `q`, `source` (UUID), `page`, and `page_size`
(up to 100). Collected text is rendered as text, never executable HTML; outbound
links are restricted to HTTP(S). No account/authentication layer is included;
the Compose ports remain bound to localhost.

The UI uses plain HTML/CSS/JavaScript served by FastAPI; no frontend build step.
To stop it while keeping the data: `docker compose -p opportunity-phase1 down`.

## Official AI feeds and GitHub releases

Three official RSS sources are included: OpenAI News, Google DeepMind, and Google AI.
Existing source choices survive reseeding; adding catalog entries requires rerunning
`seed-sources`. Restart/rebuild the app after code changes.

```sh
docker compose -p opportunity-phase1 exec api python -m app.jobs.collect seed-sources
docker compose -p opportunity-phase1 exec api python -m app.jobs.collect collect --sources openai deepmind google-ai github-releases --research-context "Selected capability research" --hours 168 --limit 5
```

The GitHub release watchlist is explicitly configured in `app/sources/catalog.py`:
`ollama/ollama`, `huggingface/transformers`, and `browser-use/browser-use`. These are
initial defaults for local models, model tooling, and browser automation; edit this
list to change coverage. The adapter accepts 1–10 validated `owner/repository`
identifiers and calls the public GitHub API without credentials. It samples one
page of up to 30 releases per repository, then returns eligible items in round-robin
order up to the shared source limit. It is not a full release-history backfill.

Drafts, undated releases, and releases outside the window are skipped. Prereleases
are included and marked in metadata. Tags, repository, author, publication date,
and release notes are preserved; Markdown is displayed as plain text in the inbox.
Failed repositories count as errors while good results can still be saved. If every
repository fails, the source check fails without advancing `last_checked_at`.
Public API rate limits apply; 403 responses are reported without repeated attempts.

This adapter tracks releases, not trending repositories, star velocity, or issues.
Revised discovery coverage remains unimplemented; see PLAN.md for the full list.
GitHub Trending and generic AI/engineering news are removed from the v1 roadmap.
Existing release and broad news adapters are candidates for research-only reuse.
The system still has no scheduled runs or paid model calls.

API contract: [GitHub list releases](https://docs.github.com/en/rest/releases/releases#list-releases).
Official feeds: [OpenAI](https://openai.com/news/rss.xml),
[DeepMind](https://deepmind.google/blog/rss.xml), and
[Google AI](https://blog.google/innovation-and-ai/technology/ai/rss/).

## Source controls

Click **Manage sources** below the source filters to enable or pause any seeded
source. Each row shows its saved-item count and last completed check. A paused
source is skipped by future collection runs; existing items stay searchable.
Changes take effect immediately and persist across restarts and reseeding. Pausing
does not cancel a collection already in progress. This control does not start collection; use Collect now or the manual CLI.

`GET /api/sources` also returns `enabled`, `last_checked_at`, and
`collection_method`. `PATCH /api/sources/{uuid}` accepts only
`{"enabled": true}` or `{"enabled": false}`, with the custom request header
`X-Requested-With: OpportunityEngine`. Unknown fields and non-boolean values
are rejected. The header and absence of CORS prevent ordinary cross-origin browser
writes; they are not authentication. Keep this local development app bound to localhost.

No migration is required for source controls. Collection run history, UI collection
triggers, and observation extraction remain next increments.

## Revised source catalog and collection scope

The catalog now contains two implemented discovery adapters, ten planned families, and eight implemented
research-only adapters. Manage sources shows hunter purposes, intended surfaces,
and availability. Planned entries have disabled controls; POST/PATCH does not turn
a catalog declaration into a working integration. Existing saved-item filters remain
visible, and all historical evidence is retained.

Default discovery keys: `google-trends`, `tiktok`, `youtube`, `app-store`,
`google-play`, `product-hunt`, `founder-stories`, `business-sales`, `advertising`,
`freelance`, `reddit`, `market-changes`. Availability is `implemented` for `google-trends` and `app-store`; the other ten remain `planned`.
Public Google Trends RSS and Apple RSS Builder feeds were verified; other access methods remain unverified.

Collection summaries include `reason`: `adapter_not_implemented` for planned
coverage or `research_only` when a legacy source lacks `--research-context`.
A skipped run can exit zero with no collected items: read the summary counts.
Use explicit `--sources` and a nonempty `--research-context` for a retained adapter.
The context is a caller-supplied scope gate, not yet a persisted ResearchTask or an
automatic relevance filter. Use existing result/time bounds for these manual runs.

Source purpose/availability are owned by the versioned catalog, separate from the
DB enabled flag. Reseeding preserves existing flags and items. The source API adds
`key`, `purpose`, `availability`, `hunters`, and `surface`; enabling a source without
an implemented adapter returns 409. No schema migration is needed.

## Attention snapshots — Google Trends and Apple charts

Two public surfaces are implemented:
- Google Trends Trending Now RSS, by country. Feed order is not a volume rank.
  Traffic is preserved as the reported text, not converted into exact search counts.
- Apple App Store overall top-free apps, by storefront. List position is stored
  as chart rank. Category-specific and paid/grossing charts are not implemented.

Both make one bounded feed request (existing retries/2 MB cap apply), with at most
50 entries per snapshot. `--country US` is the explicit initial default; two-letter
codes are accepted but availability varies. `--limit` controls sample size. These
are current surface snapshots: `--hours` does not backfill or filter chart history.
Google trend start dates are retained separately from capture time. Raw item dates
represent collection time and metadata labels this explicitly.

After rebuilding/migrating and reseeding, enable these sources in Manage sources.
Reseeding updates the collection method but preserves existing enable/pause choices.

```sh
docker compose -p opportunity-phase1 exec api python -m app.jobs.collect collect --sources google-trends app-store --country US --limit 10
```

Each successful call stores a `source_snapshots` row in the same transaction as
raw-item ingestion. Repeated apps/queries stay deduplicated in the inbox while every
snapshot remains in history. The inbox retains first-seen raw evidence; inspect
history for current ranks. Revision `94bf12a7c001` adds this table without changing
existing evidence; its downgrade removes snapshot history only.

Open **Trend & chart history** for the latest 20 snapshots, also served by
`GET /api/snapshots?source=<optional UUID>`. Apple rank change is previous rank minus
current rank (positive means moved up), comparing the latest earlier complete
snapshot with the same source, country, surface and sample limit. Partial snapshots
show no comparisons. Absence from a previous sample is not a claim of first-ever
appearance. Google traffic buckets do not yield calculated growth percentages.
Snapshots and raw items are evidence, not extracted observations or opportunities.

References: [Google Trending Now and RSS export](https://support.google.com/trends/answer/3076011?hl=en),
[Apple RSS Builder](https://rss.marketingtools.apple.com/).

## Runs, tasks and the worker

Collection runs on a durable task queue in PostgreSQL. A **run** is one pass of the
`daily` workflow; its stages create **tasks**, one per enabled discovery source. The
`worker` service claims tasks, keeps them leased while it works, and records the result.
Design notes: `docs/plans/2026-09-21-durable-workflow-design.md`.

Start everything with `docker compose -p <project> up --build -d`. The worker schedules
one run per six-hour slot (`COLLECTION_INTERVAL_HOURS`, `COLLECTION_COUNTRY`,
`COLLECTION_LIMIT`), skips paused, research-only and planned sources, and polls every
five seconds for work. Missed slots are not replayed. Several workers can run at once:
a task is claimed with `FOR UPDATE SKIP LOCKED`, and one run per slot is guaranteed by a
unique run key.

**Failure handling.** Each attempt holds a 60-second lease, renewed while the handler
works. If a worker dies, the lease expires and another worker re-claims the task, which
counts as a new attempt. Collection has a 45-second timeout per task. Retryable failures
come back after roughly 30s, 2m, then 8m; after three attempts a task is `dead` and its
run finishes as `partial`. A task's evidence and its result are written in one
transaction that re-checks the lease, so a task that ran twice still stores its evidence
once. `scripts/crash_test.sh` kills the worker mid-run and asserts exactly that.

**API.** `POST /api/runs` queues a manual run (`country`, `limit`) and returns
immediately with 201; the worker picks it up within seconds. It needs the same
`X-Requested-With: OpportunityEngine` header as source settings. `GET /api/runs` lists
the latest 30 runs with task counts, `GET /api/runs/{id}` shows each task with attempts,
errors and results, and `POST /api/tasks/{id}/retry` returns a dead task to the queue.
There is no authentication; keep the app bound to localhost.

**CLI.** `python -m app.jobs.collect collect --country US --limit 10` queues a run for
the worker and prints its key. `seed-sources` is unchanged.

Migration `c1d2e3f40001` adds `runs` and `tasks`. The older `collection_runs` table is
left in place for history but is no longer written; the advisory-lock runner, the
`collector` service and `POST /api/collection-runs` are gone.

## Investigating entities

A chart entry is a name and a rank, which is not evidence, so nothing can honestly be
extracted from it. Between collection and extraction the `investigating` stage takes a
few apps the charts surfaced and fetches their public App Store record: description,
price, rating count, genres, release and update dates. That record is saved as its own
raw item (`external_id` `app-details:<country>:<id>`, the lookup URL as its source), so
extraction has text worth quoting.

Bounded on purpose: `INVESTIGATE_LIMIT_PER_RUN` apps per run (default 5), one request
each, no link following, and each app is investigated once — the task key is the app, so
a later run skips it. An app with no public record returns `{"details": 0}` rather than
inventing one.

The record is what the publisher wrote, so its description is marketing copy. Ratings are
cumulative totals, not growth. Both limitations are stored with the item.

## Web search

`SEARCH_PROVIDER` is `none` until a key exists. With `brave` and `BRAVE_API_KEY`, searches
run through a gateway that works like the model gateway: the run's budget is reserved
first, the query, its results, cost and latency are stored in `web_searches`, and a
repeated query returns the stored results instead of paying again. `SEARCH_PRICE_PER_1000`
sets the price used for accounting. Nothing calls search yet; it is the dependency for
targeted-search sources and for research.

## Observations and model calls

After collection, the `extracting` stage queues one task per raw item that has no
successful extraction for the current prompt version (newest first, `EXTRACT_LIMIT_PER_RUN`
per run, default 25). Bumping the prompt version re-extracts everything; items left over
by a failed or budget-limited run are picked up by the next run.

**Prompts are files.** `prompts/observation_extractor_v3.md` is the current one and its
filename is the version stored on every call and every observation. A run can override it
with `prompt_version` in its params, which changes the task keys, so switching versions
re-extracts rather than silently mixing results.

**Grounding.** Each observation must carry an `evidence_quote` that really appears in the
item's title or content, compared after normalizing whitespace and case. Anything else is
dropped and counted as `ungrounded` in the task result. Finding nothing is a valid result
and the normal one for a chart entry or a bare keyword.

**Routing.** `LLM_ROUTE_EXTRACT` is `<provider>:<model>`, with provider `ollama` or
`openrouter`; no model name appears in the code. Both speak the same OpenAI-compatible
API, so switching is configuration. Local runs need Ollama reachable at
`OLLAMA_BASE_URL` (`host.docker.internal` from Compose); OpenRouter needs
`OPENROUTER_API_KEY`.

**Cost and budget.** Every call is stored in `llm_calls` with purpose, model, prompt
version, tokens, cost, latency, status and the validated output. A repeated step key
returns the stored reply instead of paying again, which is what makes a retried task
cheap. Cost comes from the provider when it reports one, otherwise from `LLM_PRICES`
(dollars per million tokens); local models are free. Each run holds
`DAILY_LLM_BUDGET_USD` divided by the runs per day, reserved before each call and
corrected afterwards. When a run is out of budget the remaining extract tasks are
cancelled and their items wait for the next run.

**Bad output.** A reply that does not match the schema gets one repair attempt that
includes the validation error; a second failure is permanent, so the task dies rather
than burning the budget on retries.

Migrations: `d4e5f6a70002` adds `llm_calls`; `e5f6a7b80003` adds `prompt_version`,
`llm_call_id` and `ordinal` to observations.

## Evals

`evals/dataset.json` holds 51 real collected items labelled by hand: `observation` when a
careful reader should report something, `nothing` when an empty result is correct, and
`either` for the defensible middle, which is not scored. Most items are labelled
`nothing`, because most of what this system collects is a chart rank or a search keyword.

```sh
python -m app.evals.run --route ollama:llama3.2 --prompt observation_extractor_v3
```

Reports land in `evals/reports/`. Calls are cached by dataset, item, model and prompt
version, so re-scoring the same combination is free and instant; changing the prompt or
the model pays once.

What the numbers mean:

- **invented_rate** — items labelled `nothing` where the model reported something anyway.
  This is the number that matters: a model that finds signal everywhere is not a filter.
- **recall** — items labelled `observation` where the model reported something grounded.
- **ungrounded_rate** — observations dropped because the quote is not in the source.
- **restated** — "evidence" that is only the item's title quoted back.

Measured on llama3.2 (local, free), same dataset:

| prompt | invented | recall | ungrounded | restated |
| --- | --- | --- | --- | --- |
| v1 | 35/39 (90%) | 8/8 | 24% | 2 |
| v2 | 14/39 (36%) | 5/8 | 34% | 0 |
| v3 | 1/39 (3%) | 5/8 | 31% | 1 |

v1 called almost everything interesting. v2 added the rule that a launch blurb is not a
change, and v3 added that a search-traffic figure and a chart rank are not evidence. The
three recall losses are the same stories detected but quoted inaccurately by a 3B model
(a mangled `$`, an escaped apostrophe, an invented `$12.5000`), so the grounding check
drops them. Grounding ignores punctuation style but never digits.

## Product Hunt — New Business discovery

Product Hunt now uses its public Atom feed at https://www.producthunt.com/feed.
One bounded feed fetch per run; no product-site or discussion crawling, API token,
revenue inference, vote count, or ranking inference. Recently updated listings are
selected within the 48-hour automatic collection window, up to the configured limit.
The selected timestamp is the update time, falling back to publication when absent.
Original feed publication/update values are preserved in metadata and item details.
An update is not proof of a new launch; descriptions are publisher claims.

The automatic worker and manual API defaults share the implemented discovery catalog:
Google Trends, Apple charts, Product Hunt. Product Hunt is global; the country setting
only affects the chart/trend adapters. Other nine discovery families remain planned.
Source pause flags are still respected; enable Product Hunt after upgrading an existing
installation, since reseeding preserves the earlier disabled flag. No migration needed.
The manual API accepts up to twelve distinct implemented discovery keys; only three
are currently available. Run duration is bounded at45 seconds per source.

## Indie Hackers featured founder stories

The founder-stories adapter retrieves only https://www.indiehackers.com/ and reads
its first featured-story section. The tested feed.xml path returned HTML, not RSS,
so this is explicitly a bounded HTML listing adapter. It does not crawl posts,
comments, profiles, case-study databases, paid content, or external links.

Only featured titles/summaries with money-related text (currency, MRR/ARR, revenue,
profit, income or monetization) are candidates. This is a rough collection filter,
not an AI observation, proof of demand, verified revenue, or exhaustive coverage.
Titles and public summaries are preserved as reported claims. Publication dates
are not available in this listing: the saved date is collection time, labeled in
metadata and the detail evidence notice. The CLI hours window does not filter or
backfill these undated current listings. URL/content deduplication retains first evidence.

One request per run, the shared 2 MB response/retry bounds, at most50 candidate
listings, and the configured result limit. A missing/empty featured section fails
visibly because the HTML layout may change. Non-money featured stories are skipped.
Reseeding preserves source pause choices; the new adapter must be enabled once on
existing installations. It is included automatically thereafter.

Four discovery families are now implemented: Google Trends, Apple charts,
Product Hunt and founder stories. Eight remain planned. The latter two are global;
country applies only to chart/trend sources. No new schema or paid access required.

## Change Hunter — initial Shopify commerce coverage

The selected market/platform-change family now has one implemented surface:
Shopify's official changelog RSS at https://changelog.shopify.com/feed, advertised
on its homepage. This is partial coverage of the family, not broad news, general
market search, or regulatory monitoring.

A transparent rule filter requires an economic/distribution/rules topic and a
change expression in the same title or sentence. It rejects cosmetic redesigns,
new-look announcements, outages and routine engineering updates. Candidates carry
`change_kind`, `matching_evidence`, `filter_version`, and `coverage_scope` metadata.
These are raw candidates, not extracted observations or proven opportunities; the
heuristic can miss valid changes or include weak ones. Later observation extraction
must assess what actually became economically or technically possible.

One capped feed request, up to100 recent normalized candidates, final result cap50
or the requested limit. The existing time window applies (48h scheduled). No linked
pages are crawled. Zero matching changes is a successful empty run. Enable the
source once on existing installations; subsequent six-hour cycles include it.
Five source families have implemented adapters; seven remain planned. Broader
market/regulatory coverage remains planned within this partially implemented family.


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
