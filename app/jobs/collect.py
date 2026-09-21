import argparse
import asyncio
import json
import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from app.collectors.base import CollectionContext
from app.collectors.registry import build_collector
from app.config import Settings
from app.database import build_engine
from app.logging import configure_logging
from app.services.ingestion import IngestionSummary, get_source, persist_result, seed_sources
from app.sources.catalog import CATALOG, DISCOVERY_KEYS


async def collect_source(session, client, key, context, *, research_context=None):
    definition = CATALOG[key]
    if definition.purpose == "research" and not (research_context or "").strip():
        return IngestionSummary(source=definition.name, skipped=1, reason="research_only")
    if definition.availability != "implemented":
        return IngestionSummary(source=definition.name, skipped=1, reason="adapter_not_implemented")
    source = get_source(session, key)
    if not source.enabled:
        return IngestionSummary(source=source.name, disabled=True)
    collector = build_collector(key, client)
    result = await collector.collect(context)
    return persist_result(session, source, result)


async def run(args, settings):
    engine = build_engine(settings)
    try:
        if args.command == "seed-sources":
            with Session(engine) as session:
                seed_sources(session)
            print(json.dumps({"seeded": list(CATALOG)}))
            return 0
        now = datetime.now(UTC)
        context = CollectionContext(
            since=now - timedelta(hours=args.hours),
            until=now,
            max_results=args.limit,
            queries=args.hn_modes,
            country=args.country,
        )
        from app.services.collection_runs import CollectionBusy, execute_run

        try:
            with engine.connect() as connection:
                result = await execute_run(
                    connection,
                    args.sources,
                    context,
                    trigger="cli",
                    research_context=args.research_context,
                )
        except CollectionBusy:
            print(json.dumps({"error": "collection_already_running"}))
            return 1
        print(json.dumps(result))
        return int(result["status"] in {"failed", "partial", "interrupted"})

    finally:
        engine.dispose()


def main():
    parser = argparse.ArgumentParser(description="Manual source collection; no LLM calls")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("seed-sources")
    collect = sub.add_parser("collect")
    collect.add_argument("--sources", nargs="+", choices=CATALOG, default=list(DISCOVERY_KEYS))
    collect.add_argument(
        "--research-context", help="Explicit opportunity/question for research-only sources"
    )
    collect.add_argument(
        "--country", default="US", help="Two-letter country code for charts/trends"
    )
    collect.add_argument("--hours", type=int, default=48)
    collect.add_argument("--limit", type=int, default=50)
    collect.add_argument(
        "--hn-modes",
        nargs="+",
        choices=["top", "new", "show", "ask"],
        default=["top", "new", "show"],
    )
    args = parser.parse_args()
    if args.command == "collect" and (not 1 <= args.limit <= 200 or not 1 <= args.hours <= 168):
        parser.error("limit must be 1–200 and hours must be 1–168")
    settings = Settings()
    configure_logging(settings.log_level)
    # HTTP client logging can expose remote query strings; use collection summaries instead.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    raise SystemExit(asyncio.run(run(args, settings)))


if __name__ == "__main__":
    main()
