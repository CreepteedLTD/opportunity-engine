import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import OpportunityCheck
from tests.test_generate import an_opportunity


def a_check(opp, **values):
    return OpportunityCheck(
        opportunity_id=opp.id,
        prompt_version="v",
        outcome="passed",
        crowded_verdict="pass",
        crowded_reason="",
        doable_verdict="pass",
        doable_reason="",
        **values,
    )


@pytest.mark.integration
def test_screened_out_status_and_one_check_per_idea(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        opp = an_opportunity(session)
        opp.status = "screened_out"
        session.add(a_check(opp))
        session.flush()
        session.add(a_check(opp))
        with pytest.raises(IntegrityError):
            session.flush()
