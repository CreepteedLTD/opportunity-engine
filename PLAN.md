# Opportunity Discovery System — implementation plan

Updated 2026-09-18. This is the authoritative local plan. The source strategy below
replaces the original source list and conflicting schedules/examples; it is not an
additional strategy. Recovered from “Breaking out of poverty”
(chatgpt-conversation://6aa2c2cf-3fe8-83ed-804d-8b111ce60ccc).
The available original plan ends after Phase 1 in Part 22. The continuation at the
end is a proposed implementation order, not a verbatim recovered original.

Status: the foundation, legacy collectors, raw-item inbox, and source enable/pause
controls exist. The revised catalog and collection selection are implemented; the twelve new
adapters and hunter analysis remain planned. README.md describes running behavior; HANDOFF.md records current state.

## 1. Goal

Build a system that continuously discovers potentially interesting tech/business/content opportunities from a fixed set of sources.

The system must:

- collect raw signals from selected sources;
- store observations with source evidence;
- avoid repeatedly processing the same information;
- generate opportunity hypotheses from observations;
- combine unrelated observations when useful;
- research promising opportunities more deeply;
- preserve rejected ideas and rejection reasons;
- collect explicit human feedback;
- use that feedback to improve future source/query selection;
- produce daily observations and a weekly shortlist;
- allow the system to say "nothing interesting found."

The system must NOT optimize for generating lots of startup ideas.

It should optimize for finding **interesting, evidence-backed opportunities**.

Possible opportunities include:

- SaaS;
- consumer apps;
- mobile apps;
- websites;
- landing-page businesses;
- lead generation;
- automation services;
- content businesses;
- TikTok/YouTube/Instagram formats;
- browser extensions;
- data products;
- developer tools;
- AI-powered services;
- marketplaces;
- local businesses enhanced by software;
- arbitrage created by new technology;
- clones/localization;
- strange experimental ideas.

---

# PART 1 — Technical foundation

## 2. Suggested stack

Use:

- Python 3.12
- FastAPI
- PostgreSQL
- SQLAlchemy
- Alembic
- Pydantic
- OpenAI API
- APScheduler initially
- httpx
- BeautifulSoup only where needed
- feedparser for RSS
- Playwright only when absolutely necessary
- pytest
- Docker Compose

Do not introduce Kafka, Redis, Celery, Kubernetes, LangChain, etc. in v1.

Keep the system boring.

Repository structure:

```text
opportunity-engine/
    app/
        api/
        collectors/
        discovery/
        llm/
        models/
        orchestration/
        research/
        scoring/
        services/
        sources/
        jobs/
    migrations/
    tests/
    scripts/
    docker/
    pyproject.toml
    docker-compose.yml
    .env.example
    README.md
```

---

# PART 2 — Core data model

## 3. Source

Represents somewhere information comes from.

Fields:

```text
id
name
source_type
base_url
enabled
collection_method
default_frequency
topics
quality_score
signal_score
last_checked_at
created_at
updated_at
```

Example `source_type`:

```text
news
product_launch
developer
trend
marketplace
social
jobs
official_blog
app_store
search
```

Example `collection_method`:

```text
rss
api
html
search
manual
```

---

## 4. SourceQuery

Represents a reusable discovery strategy.

This is important because eventually we want to learn which queries work.

Fields:

```text
id
source_id
name
query
query_family
topics
enabled
weight
runs
observations_generated
interesting_observations
opportunities_generated
positive_feedback_count
negative_feedback_count
last_run_at
```

Example:

```text
source: Google Search

query_family:
new_capability

query:
"new API" AI video after:2026-09-01
```

---

## 5. RawItem

Store fetched material before AI analysis.

Fields:

```text
id
source_id
source_query_id nullable
external_id nullable
url
title
author nullable
published_at nullable
fetched_at
content
content_hash
metadata JSONB
processing_status
```

Unique constraints should prevent duplicates by:

```text
external_id
or
canonical URL
or
content_hash
```

Do not send duplicate material repeatedly to the model.

---

## 6. Observation

This is the most important object.

An observation is NOT an idea.

Example:

> Several new tools are using real-time voice models to interact with users at less than $0.10/minute.

Fields:

```text
id
raw_item_id
source_id

title
summary

observation_type
topics

why_interesting

novelty_score
commercial_signal_score
change_score
weirdness_score
confidence_score

evidence_quote nullable
source_url

observed_at
created_at
```

Possible `observation_type`:

```text
new_capability
price_change
behavior_change
growing_trend
new_product
business_model
customer_pain
manual_work
regulatory_change
distribution_change
successful_business
viral_format
new_platform
market_shift
unexpected_behavior
other
```

Observations must always link back to evidence.

---

# PART 3 — Revised v1 discovery strategy

## 7. Purpose and source set

Detect changes in **attention, money, behavior, distribution, and market conditions**.
Do not primarily monitor developer/engineering sources or generic AI news.

The source strategy must answer:

- Where is attention moving?
- Where is money being spent?
- What behavior is changing?
- What distribution channel is changing?
- What newly became possible?
- What existing small businesses are proving demand?
- What strange thing might be exploitable?

Sources produce observations, not startup ideas. Opportunities are generated later
by combining and interpreting observations.

Use exactly these twelve source families for v1:

1. Google Trends
2. TikTok trend surfaces / TikTok Creative Center
3. YouTube
4. Apple App Store charts
5. Google Play charts
6. Product Hunt
7. Indie Hackers / founder revenue stories
8. Acquire.com / business-for-sale marketplaces
9. Meta Ads Library and similar advertising signals
10. Upwork / freelance marketplaces
11. Reddit, selectively
12. Selected news/search for market, platform, regulatory, pricing, and distribution changes

These are coverage targets, not claims that automated access is already available.
Validate the access method for each adapter before implementing it. Use bounded
public surfaces, permitted APIs, feeds, targeted search, or explicit manual input
when appropriate. Record unavailable coverage visibly; do not silently substitute
generic engineering or AI feeds.

### 7.1 Attention Hunter

Sources: Google Trends, TikTok, YouTube, Apple App Store, Google Play.

Look for sudden growth, breakout searches, new content formats, rapidly growing
channels/videos, new apps entering charts, category shifts, and unusual consumer
behavior.

Possible resulting opportunities include consumer apps, content businesses,
landing pages, affiliate businesses, generators, creator tools, simple utilities,
and local or regional products.

### 7.2 Money Hunter

Sources: Acquire.com/business-for-sale marketplaces, Upwork/freelance marketplaces,
Meta Ads Library/similar advertising signals, founder revenue reports.

Look for simple businesses with real revenue, repeated paid freelance tasks,
categories receiving sustained advertising spend, attractive margins, repetitive
work performed manually, and products that appear expensive relative to technical
complexity.

### 7.3 New Business Hunter

Sources: Product Hunt, Indie Hackers, founder/operator posts discoverable through search.

Look for emerging product categories, repeated business models, small products
reaching meaningful revenue, new distribution methods, unusual monetization
strategies, and simple products gaining traction.

### 7.4 Change Hunter

Sources: selected business/technology news, platform announcements, regulation,
pricing announcements, API/platform capability announcements.

Look specifically for cost reductions, new platform capabilities, newly permitted
or prohibited behavior, distribution changes, new regulations, payment changes,
marketplace changes, and monetization changes.

Do NOT summarize general news. Only create observations when the change could
alter what is economically or technically possible. Explain the affected workflow,
market, or distribution mechanism and link to evidence of the actual change.
A specific AI/API pricing or capability announcement can qualify; a generic AI
news feed is not a default discovery source.

### 7.5 Weirdness Hunter

Sources: Reddit, TikTok, YouTube, consumer communities found through search.

Look for strange new behavior, niche communities growing quickly, unexpected uses
of technology, memes or formats spreading, unusual buying behavior, emerging
hobbies, new creator behavior, and signals that could support intentionally weird
or experimental businesses.

Hunters describe signal purposes, not a requirement to run five autonomous agents.
One source may support multiple hunters.

### 7.6 Staged collection — no platform-wide crawling

1. Monitor charts, trends, listings, feeds, search results, and other high-signal surfaces.
2. Identify interesting entities or trends.
3. Only then investigate individual products, reviews, communities, competitors,
   pricing, and other details.

Examples:

- Do not scrape every App Store review. Detect an interesting app/category first,
  then inspect reviews for selected apps.
- Do not crawl Reddit. Use targeted search and selected threads.
- Do not crawl Upwork. Run targeted job searches.
- Do not crawl YouTube. Detect selected fast-growing videos/channels/topics.

Keep explicit limits on pages, queries, entities, date windows, and follow-up depth.
Persist comparable historical chart/trend snapshots: a single ranking is not proof
of growth. Record geography, category, metric, time window, and baseline where available.
Keep reported revenue, asking prices, job budgets, observed ads, and verified revenue
distinct. Ad persistence is a signal, not proof of spend or profitability; unknown
metrics remain unknown. These evidence rules guide implementation without assuming
any platform exposes a particular field.

### 7.7 Removed from v1 primary discovery

Do not use these as default discovery sources:

- GitHub Trending
- Stack Overflow
- Generic developer blogs
- Broad GitHub issue mining
- Generic AI news feeds
- Generic engineering news

They may be used during research of a specific opportunity. The existing GitHub
release watchlist is also research-only under this strategy. HN and broad
TechCrunch/The Verge/Ars/AI-feed monitoring are not retained as default discovery
merely because adapters were already built. Selected qualifying platform or market
changes may enter through Change Hunter's targeted surfaces.

### 7.8 Transition from the current implementation

Preserve the existing 23 raw items and reusable collection infrastructure.
In the next implementation increment, separate default discovery from research-only
sources, retire the legacy broad feeds from default collection, and add the revised
catalog with explicit access/availability status. Do not equate a catalog entry with
a working adapter. Update collector selection, seeding, UI labels, fixtures, and docs
together. Existing data and manually configured settings must be handled explicitly.

Catalog alignment is implemented: default collection selects the twelve discovery
families and reports unavailable adapters explicitly. The eight legacy adapters
require an explicit research context. Existing enabled flags and evidence are
preserved; planned sources are seeded disabled and cannot be enabled through the API.

---

# PART 4 — Collector abstraction

## 8. Collector interface

Every collector must implement something conceptually like:

```python
class Collector:
    async def collect(self, context: CollectionContext) -> list[RawItem]: ...
```

CollectionContext should include:

```text
since
until
queries
topics
max_results
```

Collectors must NOT contain business/opportunity logic.

Their only job:

```text
retrieve
normalize
deduplicate
store
```

---

# PART 5 — Observation extraction

## 9. Observation Agent

Run after new RawItems are stored.

Input:

```text
raw chart/trend/listing/product/job/selected article/etc.
```

Output structured JSON.

Example schema:

```json
{
  "interesting": true,
  "observations": [
    {
      "title": "...",
      "summary": "...",
      "observation_type": "new_capability",
      "topics": ["video", "ai"],
      "why_interesting": "...",
      "novelty_score": 7,
      "commercial_signal_score": 4,
      "change_score": 9,
      "weirdness_score": 6,
      "confidence_score": 8
    }
  ]
}
```

Important prompt rule:

```text
Do not generate business ideas.

Only identify noteworthy observations contained in or strongly implied by the source.

Return no observations if nothing is significant.
```

This separation is critical.

---

# PART 6 — Observation deduplication

## 10. Deduplication

Use two layers.

### Exact

```text
URL
external ID
content hash
```

### Semantic

Generate embeddings for Observation summaries.

Before inserting a new observation:

- search observations from the previous 30 days;
- find nearest neighbors;
- if similarity exceeds threshold, ask a cheap model whether they represent the same underlying event.

If duplicates:

```text
link additional evidence to existing observation
```

Do not simply discard the duplicate.

Repeated independent evidence can increase confidence.

Create:

```text
observation_evidence
```

with:

```text
observation_id
raw_item_id
source_id
```

---

# PART 7 — Opportunity generation

## 11. Opportunity Generator

This agent receives observations, not raw internet content.

It should run in several modes.

### Mode A — individual observation

Ask:

```text
Does this observation create any plausible opportunity?
```

### Mode B — observation combinations

Take recent high-interest observations and intentionally combine them.

Examples:

```text
new capability + behavior change
new capability + manual work
trend + distribution change
viral format + cheap generation
regulation + existing workflow
successful product + underserved geography
```

### Mode C — weird exploration

Deliberately allow:

```text
content
games
memes
social accounts
affiliate sites
lead generation
simple landing pages
tiny paid tools
consumer experiments
```

Do not bias toward SaaS.

---

# PART 8 — Opportunity model

## 12. Opportunity

Fields:

```text
id
title
summary

status

opportunity_type
business_model

target_user
problem_or_behavior
proposed_mechanism

why_now
distribution_hypothesis
monetization_hypothesis

technical_complexity
initial_cost
time_to_test

novelty_score
evidence_score
distribution_score
monetization_score
technical_fit_score
weirdness_score
overall_interest_score

created_at
updated_at
```

Statuses:

```text
candidate
researching
promising
validating
build
rejected
parked
```

These statuses are the "state machine."

No special state-machine framework is necessary.

Changing the database status is enough.

---

## 13. Opportunity ↔ Observation relationship

Many-to-many table:

```text
opportunity_observations
```

This lets one opportunity be supported by:

```text
technology observation
trend observation
customer pain
successful competitor
etc.
```

---

# PART 9 — Research system

## 14. ResearchTask

Every opportunity can have explicit unanswered questions.

Fields:

```text
id
opportunity_id
task_type
question
priority
status
result
sources JSONB
created_at
completed_at
```

Possible task types:

```text
competitors
pricing
market
users
distribution
technology
reviews
regulation
business_model
validation
other
```

---

## 15. Research planner

For a candidate opportunity, an LLM decides:

```text
What do we need to know before this deserves more attention?
```

Example:

```text
Opportunity:
AI video localization for real-estate listings.

Questions:
1. Who already sells this?
2. How much do they charge?
3. Are agents actually producing video?
4. What distribution channel could reach agents?
5. Can current APIs produce acceptable quality?
```

Create ResearchTask rows.

---

## 16. Research executor

Run research tasks independently.

Use web search deliberately.

Search queries should come from the research question.

Example:

```text
task:
Determine competitors.

queries:
"AI real estate video generator"
"property listing video AI"
"real estate automatic video SaaS"
```

Store:

```text
queries used
URLs inspected
findings
evidence
confidence
```

No vague "researched web" result.

---

# PART 10 — Human feedback

## 17. Feedback

Fields:

```text
id
opportunity_id

interest_score
would_build
technical_fit
personal_interest
sales_confidence

comment

created_at
```

Example:

```text
interest_score: 8
would_build: maybe

comment:
"Interesting technology but I have no idea how we'd reach customers."
```

---

## 18. Feedback interpreter

Convert free-text feedback into explicit research/action signals.

Example:

```text
"I don't know how we'd reach customers"
```

creates:

```text
ResearchTask:
Investigate realistic distribution channels.
```

Do NOT allow feedback to silently modify prompts.

Keep the interpretation visible and auditable.

---

# PART 11 — Learning loop

## 19. Source performance

Track:

```text
RawItems collected
Observations created
High-scoring observations
Opportunities produced
Opportunities receiving positive feedback
```

Calculate rolling effectiveness.

Do not immediately let AI disable sources.

Initially produce recommendations such as:

```text
App Store chart movement:
high useful-signal rate

Selected market-change searches:
many items, few interesting observations

Query family "viral AI content":
high opportunity yield
```

Human approves major strategy changes.

---

## 20. Query evolution

Allow the orchestrator to propose:

```text
new query
increase weight
decrease weight
disable query
new category
```

Store changes in a history table:

```text
strategy_changes
```

Fields:

```text
what_changed
why
evidence
approved
created_at
```

This makes "self improvement" measurable rather than magical.

---

# PART 12 — Scheduling

## 21. Initial schedules

Scheduling is deferred until access, quality, request limits, and budgets are verified.
Do not run everything constantly. These are proposed cadences, not active jobs.

- Attention surfaces: collect comparable Google Trends, app-chart, and selected
  TikTok/YouTube snapshots up to every six hours where supported and useful.
- Daily bounded discovery: Product Hunt, founder revenue stories, selected marketplace
  listings, advertising signals, freelance searches, selective Reddit/community
  searches, and qualifying market/platform change searches.
- After collection: extract observations and deduplicate, within configured budgets.
- Daily evening: generate opportunities from new/recent observations; create limited
  research tasks for the best candidates.
- Weekly: generate a synthesis report and source/query performance review.

Configure cadence per surface; mark unsupported or manual-only surfaces clearly.
Do not schedule HN, GitHub, broad engineering news, or generic AI feeds as default
discovery. Respect the staged collection rule before any follow-up research.

---

# PART 13 — Orchestrator

## 22. V1 orchestrator should be code, not an LLM agent

Example:

```python
async def daily_pipeline():
    await collect_sources()
    await extract_observations()
    await deduplicate_observations()
    await generate_opportunities()
    await plan_research_for_top_candidates()
    await execute_research_budget()
```

Use LLMs inside individual steps.

Do not let one giant agent decide everything.

This makes failures understandable.

Later we can introduce a more autonomous orchestrator.

---

# PART 14 — Budgets and limits

## 23. Hard limits

Important to stop runaway costs.

Configuration:

```text
max_items_per_source_per_run
max_articles_analyzed_per_day
max_observations_per_day
max_opportunity_generation_calls
max_research_tasks_per_day
max_web_queries_per_research_task
daily_llm_budget_usd
```

Suggested initial limits:

```text
RawItems/day: 200–400
LLM-analyzed items/day: <=100
Observations/day: <=30
New opportunities/day: <=5
Deeply researched opportunities/day: <=2
```

These can be changed after observing quality.

---

# PART 15 — Scoring

## 24. Do not create one magic score initially

Preserve separate dimensions:

```text
novelty
evidence
timing
monetization
distribution
technical_fit
weirdness
personal_interest
```

An idea like:

> viral AI TikTok character channel

might score:

```text
technical_fit 9
distribution 8
evidence 5
monetization 3
weirdness 10
```

We may still want to experiment with it.

One combined score would hide that.

---

# PART 16 — API

## 25. Basic FastAPI endpoints

### Sources

```text
GET /sources
POST /sources
PATCH /sources/{id}
```

### Observations

```text
GET /observations
GET /observations/{id}
```

Filters:

```text
date
source
type
topic
minimum score
```

### Opportunities

```text
GET /opportunities
GET /opportunities/{id}
PATCH /opportunities/{id}
```

### Feedback

```text
POST /opportunities/{id}/feedback
```

### Research

```text
GET /opportunities/{id}/research
POST /opportunities/{id}/research
```

### Jobs

```text
POST /jobs/collect
POST /jobs/process
POST /jobs/generate-opportunities
POST /jobs/research
```

Useful for manual testing.

---

# PART 17 — UI

## 26. Do not build a sophisticated UI initially

Start with a minimal web interface.

Pages:

### Inbox

Recent observations.

Show:

```text
title
source
observation type
short explanation
source link
scores
```

### Opportunities

Cards/table with:

```text
title
status
why now
supporting observations
research completeness
```

### Opportunity detail

Show:

```text
hypothesis
evidence
research
competitors
risks
unknowns
feedback
```

Buttons:

```text
Interesting
Not interesting
Research more
Reject
Park
Validate
```

### System page

Show:

```text
source performance
query performance
LLM/API spend
pipeline health
```

A simple server-rendered UI or small React frontend is enough.

---

# PART 18 — Weekly output

## 27. Weekly report

Do not produce a giant dump.

Sections:

```text
1. Strongest opportunities — maximum 5
2. Weird experiments worth considering — maximum 3
3. Important observations that did not yet become opportunities
4. Opportunities whose evidence became stronger
5. Opportunities downgraded/rejected
6. Source/query performance
7. Suggested changes to discovery strategy
```

Each opportunity should include:

```text
What is it?
Why now?
Evidence.
Who might care?
How might it make money?
How could we test it cheaply?
Biggest unknown.
```

---

# PART 19 — Testing

## 28. Tests required

Unit tests:

```text
collector normalization
URL canonicalization
deduplication
observation schema validation
opportunity state transitions
research task lifecycle
budget limits
```

Integration tests:

```text
collector → RawItem
RawItem → Observation
Observations → Opportunity
Opportunity → ResearchTask
Feedback → follow-up ResearchTask
```

Create fixtures with saved HTML/API responses.

Tests must not rely on live APIs.

---

# PART 20 — Observability

## 29. Log every pipeline decision

For every LLM call persist:

```text
purpose
model
input item IDs
output
tokens
estimated cost
latency
success/failure
prompt version
```

Create `llm_runs`.

This is important because we will repeatedly tune prompts.

Also track:

```text
collector failures
items fetched
items deduplicated
observations produced
opportunities produced
research completed
```

---

# PART 21 — Prompt versioning

## 30. Store prompts as files

Example:

```text
prompts/
    observation_extractor_v1.md
    opportunity_generator_v1.md
    research_planner_v1.md
    research_synthesizer_v1.md
    feedback_interpreter_v1.md
```

Every `llm_run` records prompt version.

Do not hard-code large prompts throughout Python files.

---

# PART 22 — Implementation sequence

## Phase 1 — Skeleton

Build:

```text
FastAPI
Postgres
SQLAlchemy models
Alembic migrations
Docker Compose
config
logging
tests
```

No LLM yet.



## Proposed continuation after the existing implementation

The original recovered text ends above. This sequence reflects current implementation
and the user's revised strategy:

1. Align the source catalog and default collection with Part 3. Preserve historical
   evidence and make research-only, unavailable, manual, and automated coverage visible.
2. Verify access to the twelve source families and implement bounded adapters in small
   increments. Begin with accessible attention/chart signals and commercial evidence;
   do not prioritize engineering feeds because they are easy to fetch.
3. Store historical snapshots and selected entities so growth, rank changes, repeated
   paid work, and persistent advertising can be measured with honest baselines.
4. Add persisted collection run history and bounded manual UI collection, showing
   errors, skipped sources, counts, and coverage gaps.
5. Add structured observation extraction organized by the five hunter purposes.
   Implement versioned prompts, evidence requirements, LLM audit records, and budgets
   before enabling model calls. Empty observation output is valid.
6. Add semantic evidence linking, opportunity generation, targeted research, feedback,
   strategy history, and scoring as described in Parts 6–11 and 15.
7. Enable bounded scheduling and the weekly shortlist only after the manual pipeline
   works and costs are configured.

Acceptance for the source transition: the default collection path no longer selects
the removed sources; all twelve revised families have explicit coverage status;
collection is bounded and staged; growth claims have comparative evidence; Change
Hunter rejects generic news; raw evidence remains separate from opportunities.

Documentation ownership:
- PLAN.md: intended architecture and authoritative source strategy.
- README.md: implemented behavior and operating instructions.
- HANDOFF.md: current state, caveats, and next work.
- VERIFICATION.md: historical verification results; not a source-strategy specification.


## Source-alignment increment — completed 2026-09-18

Steps and completion criteria:
1. Add the twelve discovery families with hunter purposes and bounded surface descriptions. Done.
2. Mark eight legacy adapters research-only and exclude them from default collection. Done.
3. Preserve saved evidence and existing enable/pause choices; seed new planned sources disabled. Done.
4. Expose purpose, availability, and intended surfaces through the source API and UI. Done.
5. Verify default runs make no legacy requests, unavailable adapters report skips,
   reseeding preserves flags, and unimplemented sources cannot be enabled. Done.

No new platform access has been verified in this increment. Next phase: validate
access and build the first bounded chart/trend adapter with historical snapshots.
Specify geography/category and evidence semantics during that phase; do not infer
growth from one snapshot. Research context gates retained adapters but does not yet
filter their responses semantically or persist a research task.


## First attention collectors — implementation increment 2026-09-18

1. Verify official Google RSS and Apple RSS Builder access: done.
2. Implement bounded country-specific collectors, initially US and overall top-free
   Apple chart, with a maximum of 50 entries: done.
3. Preserve per-run snapshots separately from deduplicated raw evidence: done.
4. Compare Apple ranks only within matching country/surface/limit and complete
   snapshots; keep Google traffic as reported: done.
5. Expose history and source availability in the UI: done.
6. Validate normalization, request bounds, repeat ingestion, migration round trips,
   schema drift and comparisons: 56 tests passed. Live US limit10 smoke checks
   inserted 20 items with zero errors; history UI browser-verified.

Google Trending Now RSS is narrower than the full Google Trends product. Apple
category/paid charts, other discovery adapters, automatic observations and schedules
remain future work. First snapshots establish baselines, not growth claims.


## Manual collection controls — implementation increment

1. Persist run parameters, source outcomes, start/end times, and status.
2. Share the tracked runner between CLI and UI; reject overlapping runs with a
   PostgreSQL advisory lock and bound each source to 45 seconds.
3. Allow only implemented discovery sources from UI, with country and item limits.
4. Add Collect now, run history, paused-source visibility and readable errors.
5. Verify failure isolation, validation, interrupted recovery, lock release,
   cross-connection exclusion, migrations, and a live browser run.

This remains a manual in-process runner. Durable background jobs and schedules
are deferred; a stale running row is reconciled on the next accepted run.

Manual collection increment verified: 60 tests passed; live browser run completed
with per-source persisted results and no errors. Steps 1–5 above are complete.

## Operating workflow correction and automatic collection

The user wants automatic operation and a monitoring UI. Retain the already built
manual controls as optional tools; do not require them for routine collection.

Implemented sequence for automatic collection:
1. Add configurable cadence, country and bounded item limit.
2. Run a dedicated Compose collector worker for implemented discovery sources only.
3. Check persisted scheduled start time under the shared collection lock; prevent
   duplicate starts across restarts/workers and avoid replaying missed intervals.
4. Save scheduled outcomes in existing history and respect pause settings.
5. Test restart/due behavior, deploy, and verify a scheduled run.

Default: every six hours, US, ten entries per implemented source. No LLM processing
or automatic research yet. A simple minute-polling worker replaces the initially
suggested APScheduler for this one persisted cadence. Local machine uptime is required.

## Product Hunt coverage increment

1. Verify the official public Atom feed: accessible without credentials.
2. Select bounded recently updated product listings, preserving both publication and
   update timestamps, descriptions, author, source URL and evidence limitations.
3. Reuse feed normalization/deduplication; never follow individual product links.
4. Add to automatic discovery and shared manual defaults; retain enable/pause flags.
5. Test fixture-based normalization/date selection/deduplication; live smoke-check
   the adapter and update source availability.

This covers New Business listing signals only. Revenue, popularity, categories,
competitive research and opportunities are not inferred by this collector.

## Founder-story source increment

1. Verify public Indie Hackers access: RSS probe returned HTML; first featured
   homepage section is accessible and contains founder-story excerpts.
2. Implement a bounded HTML listing adapter, money-text prefilter, strict on-site
   post URLs, duplicate elimination, and no follow-up requests.
3. Preserve reported claims and clearly unknown publication dates; do not infer
   verified revenue or popularity. Fail visibly on incompatible HTML layout.
4. Add adapter to automatic discovery; preserve seeded settings and existing evidence.
5. Test bounded parsing, offsite/duplicate exclusion, unsafe content removal,
   changed-layout failure and repeated ingestion; verify a small live run.

## Initial Change Hunter collector increment

1. Verify an official, high-signal commerce platform feed: Shopify changelog RSS.
2. Apply explicit topic+change rules to titles/sentences; exclude cosmetic/general
   engineering updates and retain the matching evidence and filter version.
3. Store qualifying raw candidates only. Generate no observations at this stage.
4. Bound feed requests/candidates/results and allow an honest empty result.
5. Integrate into automatic collection, test positive/negative examples and perform
   a live check. Mark coverage clearly as Shopify-only, not all markets/regulation.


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

## Revised continuation — 2026-11-09

Supersedes the remaining order above and in docs/STATUS-2026-10-27.md. Goal: get real
opportunities in front of the user as early as possible, then improve from feedback.

1. Opportunity generator (Part 7, modes A and B; C later). Input: recent observations.
   The generator also sees recent opportunities and links a repeated observation to an
   existing one instead of creating a duplicate. Embedding-based dedup (Part 6) is
   deferred until volume needs it.
2. Opportunities list/detail UI with feedback: interesting / not interesting / park,
   plus a free-text reason (Part 17 subset). Rejected ideas and reasons are kept.
3. Model: route extraction and generation to a cheap OpenRouter model, checked against
   the llama3.2 baseline on the eval set first. Per-run budget stays enforced.
4. Brave Search key: one provider for Reddit, broader Change Hunter and research.
   Input depth beats source breadth; TikTok and Meta Ads Library stay deferred.
5. Research (Part 9) as stages on the existing task engine, not LangGraph: planner is
   one LLM call producing queries, executor runs them through the search gateway.
6. Weekly shortlist page from feedback + evidence count.

Scoring (Part 15): the seven numeric scores are dropped for now. Ranking is user
feedback plus the number of independent sources backing an opportunity. Revisit once
there is enough feedback to calibrate against.
