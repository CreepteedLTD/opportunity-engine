import asyncio
from datetime import UTC, datetime
from unittest.mock import MagicMock

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.collectors.base import CollectionContext
from app.config import Settings
from app.database import get_session
from app.main import create_app
from app.services.ingestion import collect_source, get_source, seed_sources
from app.sources.catalog import CATALOG, DISCOVERY_KEYS, coverage, implemented_discovery_keys


def test_default_discovery_has_twelve_families_and_never_fetches_legacy_sources():
    assert len(DISCOVERY_KEYS) == 12
    assert all(CATALOG[k].purpose == "discovery" for k in DISCOVERY_KEYS)
    assert not set(DISCOVERY_KEYS) & {"hn", "github-releases", "openai", "ars"}

    async def run():
        session = MagicMock()

        def unexpected(request):
            raise AssertionError("No network expected before adapters are implemented")

        async with httpx.AsyncClient(transport=httpx.MockTransport(unexpected)) as client:
            context = CollectionContext(
                since=datetime(2026, 9, 17, tzinfo=UTC), until=datetime(2026, 9, 18, tzinfo=UTC)
            )
            for key in CATALOG:
                if key in {
                    "google-trends",
                    "app-store",
                    "product-hunt",
                    "founder-stories",
                    "market-changes",
                    "reddit",
                } or key.startswith("msp-"):
                    continue
                result = await collect_source(session, client, key, context)
                assert result.inserted == 0 and result.skipped == 1
                assert result.reason == (
                    "adapter_not_implemented" if key in DISCOVERY_KEYS else "research_only"
                )
            session.execute.assert_not_called()
            session.scalar.assert_not_called()

    asyncio.run(run())


@pytest.mark.integration
def test_coverage_seeding_preserves_flags_and_blocks_unimplemented_enable(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        seed_sources(session)
        legacy = get_source(session, "hn")
        legacy.enabled = False
        session.commit()
        seed_sources(session)
        assert not get_source(session, "hn").enabled
        app = create_app(Settings(_env_file=None))
        app.dependency_overrides[get_session] = lambda: session
        with TestClient(app) as client:
            rows = client.get("/api/sources").json()
            assert len(rows) == 23
            discovery = [
                s
                for s in rows
                if s["purpose"] == "discovery" and not (s["key"] or "").startswith("msp-")
            ]
            assert len(discovery) == 12
            assert all(s["access_note"] for s in discovery)
            assert all(
                s["availability"] == "planned" and not s["enabled"]
                for s in discovery
                if s["key"]
                not in {
                    "google-trends",
                    "app-store",
                    "product-hunt",
                    "founder-stories",
                    "market-changes",
                    "reddit",
                }
            )
            response = client.patch(
                f"/api/sources/{discovery[0]['id']}",
                json={"enabled": True},
                headers={"X-Requested-With": "OpportunityEngine"},
            )
            assert response.status_code == 409
            assert all(
                s["availability"] == "implemented" for s in rows if s["purpose"] == "research"
            )


def test_access_checks_do_not_enable_unreliable_sources():
    for key in ("google-play",):
        source = CATALOG[key]
        details = coverage(source.name)
        assert details["availability"] == "planned"
        assert "2026-09-18" in details["access_note"]
        assert key not in implemented_discovery_keys()
    assert all(coverage(CATALOG[key].name)["access_note"] for key in DISCOVERY_KEYS)
    assert coverage("unknown")["access_note"] == "No collector configured."
