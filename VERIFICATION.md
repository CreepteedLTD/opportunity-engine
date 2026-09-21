# Phase 1 verification

Verified on 2026-09-17.

- Local Python 3.12.13: 10 tests passed against PostgreSQL 16.
- Docker Python 3.12.14: 10 tests passed against PostgreSQL 16.
- Ruff lint and formatting checks passed.
- Compose configuration validated and both runtime/test images built successfully.
- Compose migration service completed successfully before API startup.
- Live `/health`: 200, `{"status":"ok"}`.
- Live `/health/ready`: 200, `{"status":"ok","database":"ok"}`.
- Migration upgrade → downgrade → upgrade and Alembic drift check passed in isolated schemas.
- Two upstream test-client deprecation warnings remain (httpx compatibility and AnyIO portal alias).

The verification Compose project was named `opportunity-phase1`; its containers
were stopped after testing. Its named PostgreSQL volume was retained. Normal README
commands use Compose's directory-derived project name, so they create a separate
stack. To reuse verification data, add `-p opportunity-phase1` to Compose commands.

A local Git repository was initialized on `main`; files have not been committed.

# Initial collection increment

Verified on 2026-09-17:

- 29 tests passed locally on Python 3.12.13 and in Docker on Python 3.12.14.
- Lint and formatting checks passed.
- Ten PostgreSQL integration cases now include fixture-backed HN and Atom ingestion,
  repeat-run deduplication, disabled sources, failure timestamps, and duplicate batch handling.
- Live manual check, limit 2 per source: HN, TechCrunch, The Verge, and Ars Technica
  each inserted 2 items (8 total); zero errors.
- Second live check: all 6 RSS entries were duplicates; HN's changing lists produced
  2 new entries. Zero errors. The retained development database now contains these
  10 live raw items; tests use isolated temporary schemas.
- No schema change or additional migration was required.
- No LLM calls or schedules were added. The two upstream deprecation warnings remain.


# Browser inbox increment

- 31 tests passed in Docker, including search, literal wildcard handling, source
  filters, pagination, detail lookup, validation, and database-unavailable responses.
- Browser verified against all 10 saved items: source filtering, text search,
  detail dialog, collected text, and original-source links.
- Desktop layout visually inspected. Responsive CSS included.
- UI and database left running at http://localhost:8000 using `opportunity-phase1`.
- No database migration required; existing collected data retained.

# Official feeds and GitHub release increment — 2026-09-18

- 48 tests passed in Docker with PostgreSQL; lint and formatting checks passed.
- Added OpenAI News, Google DeepMind, Google AI, and a GitHub release watchlist.
- Verified all three official feeds live. Added 5 OpenAI items, 1 DeepMind item,
  and 5 Google AI items within a seven-day window.
- Live GitHub testing found Ollama's 100-release response exceeded the 2 MB cap.
  Reduced each repository request to 30 releases; reran all tests successfully.
- Corrected GitHub collection added 2 recent Ollama releases with zero errors.
  Transformers and browser-use had no releases within the selected window.
- Existing data preserved; the inbox now has 23 items across eight sources.
- App remains running at http://localhost:8000. Refresh inbox to load new counts.
- No schema migration, scheduling, or LLM calls introduced.

# Source controls increment — 2026-09-18

- 50 tests passed in Docker/PostgreSQL; Ruff lint/format and JavaScript syntax passed.
- Added strict source enable/pause API and Manage sources dialog with saved counts
  and last-check times. No migration required.
- Integration coverage verifies persisted flags, reseeding preservation, retained
  evidence, invalid updates, unknown IDs, and database rollback/error sanitization.
- Browser verified all eight sources and 23 items; paused and re-enabled Ars Technica
  successfully, restoring its original enabled state.
- Existing database retained; updated app left running on localhost:8000.
- Two existing upstream deprecation warnings remain. No new collection or paid calls.

# Revised source alignment — 2026-09-18

- 52 tests passed in Docker/PostgreSQL; Ruff and JavaScript syntax checks passed.
- Default discovery contains exactly twelve revised families; eight legacy adapters
  are research-only and require an explicit research context.
- Tests verify no network/database collection for planned or ungated research
  sources, preserved flags on reseeding, and blocked enabling of planned adapters.
- Seeded twenty catalog entries in the existing stack; all 23 saved items retained.
- Live default collection returned twelve adapter_not_implemented skips, zero
  fetches, zero inserts, and zero errors. This is coverage reporting, not a successful
  new-data collection run; no revised platform adapter is implemented yet.
- Browser verified all twenty source rows with purpose, availability, hunters,
  intended surfaces, disabled planned controls, and existing evidence counts.
- No schema migration, new external platform requests, schedules, or paid calls.
- Two existing upstream test-client deprecation warnings remain.

# First attention collectors — 2026-09-18

- 56 tests passed in Docker/PostgreSQL after final code changes; lint, formatting,
  and JavaScript syntax checks passed. Two upstream deprecation warnings remain.
- Snapshot migration upgrade/downgrade/upgrade and schema drift checks passed in
  isolated schemas; additive migration applied to the retained local database.
- Public Google Trending Now RSS and Apple overall top-free JSON feeds verified.
- Enabled these two new sources explicitly. Live US limit10 check inserted 10 Google
  trends and 10 Apple apps, zero errors. Database now contains 43 raw items and
  two snapshots; all 23 legacy items retained.
- Browser verified new source counts and Trend & chart history: ranks, traffic,
  source links, capture times and honest no-prior-baseline labels.
- Repeat snapshot retention and rank comparison tested with deterministic fixtures;
  no second immediate live request was needed to manufacture a comparison.
- No review crawling, automatic observations, schedules, or paid calls.

# Collect now and run history — 2026-09-18

- 60 tests passed in Docker/PostgreSQL, including partial source failures, interrupted
  run recovery, validation, lock release, and real cross-connection exclusion.
- Migration roundtrip and drift checks passed; b807caa01002 applied to existing stack.
- Lint, formatting and JavaScript syntax passed. Two upstream warnings remain.
- Browser found stale cached JS/CSS on deployment; versioned asset URLs fixed it.
- Browser Collect now completed with US limit10: Google 1 new + 9 duplicates,
  Apple 0 new + 10 duplicates, zero errors. Run history displayed persisted results.
- 44 raw items, four attention snapshots, one tracked live run. Existing data retained.
- App left running. No schedules, paid calls, or new source adapters in this increment.

# Automatic collection — 2026-09-18

- 61 tests passed; lint and formatting passed. Existing two upstream warnings remain.
- Restart-safe scheduled cadence tested: recent failed runs do not retry immediately,
  old runs become due, and the existing lock excludes concurrent workers.
- Deployed api + collector against existing data. First scheduled run completed
  successfully at 16:38 UTC and was visible through the collection-history API.
- Worker left running: every six hours, US, limit10, implemented discovery sources only.
- Existing manual controls retained; no paid calls or additional source integrations.

# Product Hunt discovery — 2026-09-18

- 63 tests passed; Ruff lint/format and JavaScript syntax checks passed.
- Tests cover recently updated listings with older publication dates, preserved
  timestamps, stripped executable HTML, canonical URLs, no follow-up requests,
  repeated-ingestion deduplication and shared source defaults.
- Live public Atom feed verified; enabled Product Hunt after preserving seed flags.
- Bounded API-triggered live run inserted10 Product Hunt listings, zero errors.
  Total54 raw items. Existing44 items preserved; no schema change.
- api and collector rebuilt; Product Hunt included at next scheduled cycle.
- Two upstream test-client warnings remain. No revenue/popularity inference.

# Featured founder stories — 2026-09-18

- 66 tests passed with PostgreSQL; lint, formatting and JS syntax checked.
- Verified strict featured-section parsing, money-text selection, duplicate/offsite
  exclusion, script removal, visible layout failure and repeat-ingestion deduplication.
- Live homepage run saved six public founder-story excerpts with zero errors.
  Total60 raw items, including all previous54. Revenue remains explicitly unverified.
- Founder source enabled; scheduled worker and API running with four discovery adapters.
- No migration, paid requests, article crawling or generated observations.

# Selected commerce changes — 2026-09-18

- 76 tests passed; lint/format/JavaScript syntax passed. Two upstream warnings remain.
- Tests distinguish pricing, payment availability, distribution and permissions;
  reject redesigns/general engineering content; verify matching evidence and one request.
- Official Shopify homepage advertises /feed; RSS verified live and source enabled.
- Live48h run completed with0 qualifying entries,0 errors; older feed entries skipped.
  Existing60 raw items preserved. Empty result is intentional, not synthetic evidence.
- api and automatic collector deployed with five implemented source families.
  Shopify is only partial coverage of selected market/platform changes.
- No migration, generated observations, paid calls or linked-page crawling.

Coverage visibility verified:77 tests pass; Ruff and JavaScript syntax checks pass.
Fixed a flaky redaction test that matched HTTP status digits inside random run IDs;
assertion now checks result details. Live API confirms12 discovery families,5
implemented and enabled,all with access notes. API and collector restarted successfully.
