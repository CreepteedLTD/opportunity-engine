import argparse
import json
import logging
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings, profile_params
from app.database import build_engine
from app.logging import configure_logging
from app.models import Task
from app.orchestration.daily import DAILY
from app.orchestration.queue import start_run
from app.services.ingestion import seed_sources
from app.sources.catalog import CATALOG, DISCOVERY_KEYS


def queue_collection(session: Session, settings: Settings, *, country: str, limit: int):
    run = start_run(session, workflow="manual", key=f"manual:{uuid.uuid4()}", stage=DAILY[0].name)
    run.params = {"country": country.upper(), "limit": limit, **profile_params(settings)}
    DAILY[0].plan(session, run)
    return run


def run(args, settings):
    engine = build_engine(settings)
    try:
        with Session(engine) as session:
            if args.command == "seed-sources":
                seed_sources(session)
                print(json.dumps({"seeded": list(CATALOG)}))
                return 0
            run = queue_collection(session, settings, country=args.country, limit=args.limit)
            session.commit()
            queued = session.scalars(select(Task.key).where(Task.run_id == run.id)).all()
        print(json.dumps({"run": run.key, "tasks": list(queued)}))
        return 0
    finally:
        engine.dispose()


def main():
    parser = argparse.ArgumentParser(description="Queue a collection run for the worker")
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
    raise SystemExit(run(args, settings))


if __name__ == "__main__":
    main()
