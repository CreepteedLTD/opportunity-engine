import uuid
from datetime import UTC, datetime

import pytest
from alembic import command
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Observation, RawItem, Source, SourceQuery

pytestmark = pytest.mark.integration


def source(session, name="Hacker News"):
    item = Source(
        name=name,
        source_type="developer",
        base_url="https://news.ycombinator.com",
        collection_method="api",
    )
    session.add(item)
    session.flush()
    return item


def raw(source_id, **changes):
    values = dict(
        source_id=source_id,
        external_id="123",
        url="https://example.com/1",
        title="Evidence",
        content="Raw evidence",
        content_hash="a" * 64,
        metadata_={"score": 5},
    )
    values.update(changes)
    return RawItem(**values)


def test_migration_roundtrip_and_drift(migrated_database):
    connection, config = migrated_database
    assert set(inspect(connection).get_table_names()) == {
        "alembic_version",
        "sources",
        "source_queries",
        "raw_items",
        "observations",
        "source_snapshots",
        "collection_runs",
        "runs",
        "tasks",
        "llm_calls",
        "web_searches",
        "opportunities",
        "opportunity_observations",
        "opportunity_feedback",
        "research_questions",
        "opportunity_checks",
    }
    command.check(config)
    connection.commit()
    command.downgrade(config, "base")
    assert inspect(connection).get_table_names() == ["alembic_version"]
    command.upgrade(config, "head")
    command.check(config)


def test_evidence_persistence(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        src = source(session)
        query = SourceQuery(
            source_id=src.id, name="Show HN", query="show", query_family="new_product"
        )
        session.add(query)
        session.flush()
        item = raw(src.id, source_query_id=query.id)
        session.add(item)
        session.flush()
        observation = Observation(
            raw_item_id=item.id,
            source_id=src.id,
            title="Change",
            summary="New capability",
            observation_type="new_capability",
            topics=["AI"],
            why_interesting="Cheaper",
            novelty_score=7,
            commercial_signal_score=4,
            change_score=8,
            weirdness_score=3,
            confidence_score=6,
            source_url=item.url,
            observed_at=datetime.now(UTC),
        )
        session.add(observation)
        session.commit()
        session.expire_all()
        assert session.get(RawItem, item.id).metadata_ == {"score": 5}
        assert session.get(Observation, observation.id).topics == ["AI"]
        assert src.created_at.tzinfo is not None
        assert query.runs == 0
        assert item.processing_status == "pending"


@pytest.mark.parametrize(
    "changes",
    [
        {"url": "https://example.com/2", "content_hash": "b" * 64},
        {"external_id": "456", "content_hash": "b" * 64},
        {"external_id": "456", "url": "https://example.com/2"},
    ],
)
def test_exact_duplicate_constraints(migrated_database, changes):
    connection, _ = migrated_database
    with Session(connection) as session:
        src = source(session)
        session.add(raw(src.id))
        session.flush()
        with pytest.raises(IntegrityError), session.begin_nested():
            session.add(raw(src.id, **changes))
            session.flush()


def test_query_source_consistency_and_score_bounds(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        first = source(session)
        second = source(session, "Other")
        query = SourceQuery(source_id=first.id, name="query", query="text", query_family="pain")
        session.add(query)
        session.flush()
        with pytest.raises(IntegrityError), session.begin_nested():
            session.add(raw(second.id, source_query_id=query.id))
            session.flush()
        with pytest.raises(IntegrityError), session.begin_nested():
            first.quality_score = 11
            session.flush()


def test_missing_evidence_rejected(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        src = source(session)
        with pytest.raises(IntegrityError), session.begin_nested():
            session.add(
                Observation(
                    raw_item_id=uuid.uuid4(),
                    source_id=src.id,
                    title="Unsupported",
                    summary="No evidence",
                    observation_type="other",
                    why_interesting="Unknown",
                    novelty_score=1,
                    commercial_signal_score=1,
                    change_score=1,
                    weirdness_score=1,
                    confidence_score=1,
                    source_url="https://example.com",
                    observed_at=datetime.now(UTC),
                )
            )
            session.flush()
