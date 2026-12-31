from datetime import datetime

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from src.database import create_db_engine, init_db
from src.models.crm import (
    ErrorQueue, FollowUp, Lead, LeadActivity, LeadScore, LeadStatus as S, WebhookEvent,
)


@pytest.fixture
def sessions(tmp_path):
    engine = create_db_engine(f"sqlite:///{tmp_path.as_posix()}/crm.db")
    try:
        init_db(engine)
        yield init_db(engine)
    finally:
        engine.dispose()


def test_crud_and_history(sessions):
    with sessions.begin() as db:
        lead = Lead(source="demo", email="Test@example.invalid", phone="+12025550123")
        db.add(lead)
        db.flush()
        assert lead.status == S.NEW
        key = lead.id
        db.add(FollowUp(lead_id=key, channel="email", scheduled_at=datetime(2030, 1, 1)))
        db.add(ErrorQueue(lead_id=key, message="Synthetic failure"))
    with sessions.begin() as db:
        lead = db.scalar(select(Lead).where(Lead.email == "test@example.invalid"))
        assert lead.id == key
        lead.owner = "Demo"
        lead.qualification["budget"] = 100
        db.flush()
        assert lead.activities[-1].kind == "updated"
        lead.activities.append(LeadActivity(kind="call"))
    with sessions.begin() as db:
        lead = db.get(Lead, key)
        assert lead.owner == "Demo" and lead.qualification == {"budget": 100}
        assert lead.updated_at >= lead.created_at
        assert [a.kind for a in lead.activities] == ["created", "updated", "call"]
        assert db.scalar(select(FollowUp)).lead_id == key
        db.delete(lead)
    with sessions() as db:
        for model in (Lead, LeadActivity, FollowUp):
            assert db.scalar(select(model)) is None
        assert db.scalar(select(ErrorQueue)).lead_id is None


def test_lifecycle(sessions):
    with sessions.begin() as db:
        lead = Lead(source="demo")
        db.add(lead)
        db.flush()
        assert len(lead.activities) == 1
        for status in (S.QUALIFYING, S.SCORED, S.FOLLOW_UP_SENT, S.HANDED_OVER, S.CLOSED):
            lead.status = status
            if status == S.SCORED:
                lead.score, lead.confidence, lead.scoring_reason = LeadScore.WARM, 0.7, "Fixture"
            db.flush()
            assert lead.activities[-1].details["status"] == status
    with sessions() as db:
        lead = db.scalar(select(Lead))
        assert lead.score == LeadScore.WARM
        assert [a.details["status"] for a in lead.activities] == list(S)[:-1]


@pytest.mark.parametrize("start", [S.NEW, S.CLOSED, S.OPTED_OUT])
def test_invalid_transition_rolls_back(sessions, start):
    with sessions.begin() as db:
        lead = Lead(source="demo")
        db.add(lead)
        db.flush()
        lead.status = start
    with pytest.raises(ValueError, match="Invalid lead transition"):
        with sessions.begin() as db:
            db.scalar(select(Lead)).status = S.SCORED
    with sessions() as db:
        assert db.scalar(select(Lead)).status == start


def test_invalid_initial_status(sessions):
    with pytest.raises(ValueError, match="start as New"):
        with sessions.begin() as db:
            db.add(Lead(source="demo", status=S.CLOSED))


def test_webhook_uniqueness_and_atomic_rollback(sessions):
    with sessions.begin() as db:
        for source in ("demo", "other"):
            db.add(WebhookEvent(source=source, idempotency_key="event-1"))
    with pytest.raises(IntegrityError, match="UNIQUE"):
        with sessions.begin() as db:
            db.add(Lead(source="demo"))
            db.flush()
            db.add(WebhookEvent(source="demo", idempotency_key="event-1"))
    with sessions() as db:
        assert db.scalar(select(Lead)) is None
        assert db.scalar(select(LeadActivity)) is None
        assert len(db.scalars(select(WebhookEvent)).all()) == 2


def test_constraints(sessions):
    for row in (Lead(source="demo", confidence=1.1), Lead(source=" "),
                LeadActivity(lead_id=999, kind="call"), ErrorQueue(message="demo", attempts=-1)):
        with pytest.raises(IntegrityError):
            with sessions.begin() as db:
                db.add(row)
