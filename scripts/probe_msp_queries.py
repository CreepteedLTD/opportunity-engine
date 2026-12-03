"""Which MSP searches still return results from the sites they target? Spends 1 search each."""

import asyncio
import time

import httpx

from app.collectors.msp import msp_collector
from app.config import Settings
from app.search.provider import BraveSearch, SearchError
from app.sources.catalog import implemented_discovery_keys


async def main() -> None:
    settings = Settings()
    if not settings.brave_api_key:
        raise SystemExit("BRAVE_API_KEY is not set")
    async with httpx.AsyncClient() as client:
        brave = BraveSearch(client, api_key=settings.brave_api_key.get_secret_value())
        for key in implemented_discovery_keys("msp"):
            collector = msp_collector(key, None)
            print(f"\n## {key} ({collector.freshness})")
            for query in collector.queries:
                try:
                    found = await brave.search(query, count=20, freshness=collector.freshness)
                except SearchError as exc:
                    print(f"ERROR {exc} | {query}")
                    continue
                finally:
                    time.sleep(1.1)
                kept = [r for r in found if collector.wanted(r.url)]
                print(f"{len(kept):>2}/{len(found):<2} | {query}")
                for r in kept[:2]:
                    print(f"      {r.title[:80]}")


if __name__ == "__main__":
    asyncio.run(main())
