from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from src.database import create_db_engine, init_db
from src.models.crm import FollowUp, Lead, LeadActivity, LeadScore, LeadStatus as S, WebhookEvent, utc_now
from src.models.webhooks import Submission
from src.services.ingestion import ingest
from src.services.routing import route_lead


@pytest.fixture
def sessions(tmp_path):
    engine = create_db_engine(f"sqlite:///{tmp_path.as_posix()}/test.db")
    factory = init_db(engine)
    with factory.begin() as db:
        lead = Lead(source="website", name="Alex Example", email="alex@example.invalid",
                    qualification={"need": "CRM demo"})
        db.add(lead)
        db.flush()
        lead.status = S.QUALIFYING
        db.flush()
        lead.status = S.SCORED
        lead.score = LeadScore.HOT
        lead.confidence = 0.8
    yield factory
    engine.dispose()


def reply(sessions, key, message):
    with sessions.begin() as db:
        ingest(db, "website", Submission(event_id=key, email="alex@example.invalid", message=message))
        return db.scalar(select(WebhookEvent.id).filter_by(idempotency_key=key))


def history(sessions):
    with sessions() as db:
        return [a.details for a in db.get(Lead, 1).activities if a.kind == "routing"]


def test_booking_and_limit(sessions):
    first = route_lead(sessions, 1)
    assert first["message"].endswith("?")
    assert route_lead(sessions, 1)["action"] == "duplicate"
    for key in ("1", "2"):
        event = reply(sessions, key, "Yes please!")
        action = route_lead(sessions, 1, reply_event_id=event)
        assert "[MEETING_LINK]" in action["message"]
        assert route_lead(sessions, 1, reply_event_id=event)["action"] == "duplicate"
    event = reply(sessions, "3", "Resend")
    assert route_lead(sessions, 1, reply_event_id=event)["reason"] == "message_limit"
    assert sum("message" in a for a in history(sessions)) == 3
    with sessions() as db:
        assert db.get(Lead, 1).status == S.FOLLOW_UP_SENT
        assert db.scalar(select(FollowUp)) is None


def test_no_availability_claim(sessions):
    old = reply(sessions, "old", "yes")
    route_lead(sessions, 1)
    for invalid in (old, 999):
        with pytest.raises(ValueError):
            route_lead(sessions, 1, reply_event_id=invalid)
    event = reply(sessions, "new", "Book tomorrow at noon")
    assert "message" not in route_lead(sessions, 1, reply_event_id=event)


@pytest.mark.parametrize("score,action,status", [
    (LeadScore.WARM, "follow_up", S.FOLLOW_UP_SENT),
    (LeadScore.COLD, "park", S.SCORED),
])
def test_non_hot(sessions, score, action, status):
    with sessions.begin() as db:
        db.get(Lead, 1).score = score
    result = route_lead(sessions, 1)
    assert result["action"] == action
    if score == LeadScore.WARM:
        assert "Alex" in result["message"] and "demo" in result["message"]
    else:
        assert "message" not in result
    route_lead(sessions, 1)
    assert len(history(sessions)) == 1
    with sessions() as db:
        assert db.get(Lead, 1).status == status


@pytest.mark.parametrize("confidence", [None, 0, 0.79])
def test_low_confidence(sessions, confidence):
    with sessions.begin() as db:
        db.get(Lead, 1).confidence = confidence
    assert route_lead(sessions, 1)["reason"] == "low_confidence"
    assert route_lead(sessions, 1)["action"] == "blocked"
    with sessions() as db:
        assert db.get(Lead, 1).status == S.HANDED_OVER


def test_review_override(sessions):
    with sessions.begin() as db:
        db.add(LeadActivity(lead_id=1, kind="scoring", details={"needs_review": True}))
    assert route_lead(sessions, 1)["reason"] == "review_required"


def test_sensitive_reply(sessions):
    route_lead(sessions, 1)
    event = reply(sessions, "new", "I have a legal complaint")
    result = route_lead(sessions, 1, reply_event_id=event)
    assert result["action"] == "handover" and "message" not in result


@pytest.mark.parametrize("message", ["STOP", "Please unsubscribe me", "Don't contact me again"])
def test_opt_out_precedes_handover(sessions, message):
    route_lead(sessions, 1)
    event = reply(sessions, "stop", message)
    with sessions() as db:
        assert db.get(Lead, 1).status == S.OPTED_OUT
    assert route_lead(sessions, 1, reply_event_id=event, sensitive_case=True)["action"] == "blocked"
    assert len(history(sessions)) == 1


def test_previous_sends_and_concurrent_retries(sessions):
    with sessions.begin() as db:
        for _ in range(2):
            db.add(FollowUp(lead_id=1, channel="demo", scheduled_at=utc_now(), sent_at=utc_now()))
    with ThreadPoolExecutor(max_workers=3) as pool:
        actions = list(pool.map(lambda _: route_lead(sessions, 1)["action"], range(3)))
    assert actions.count("consultation") == 1
    event = reply(sessions, "new", "yes")
    assert route_lead(sessions, 1, reply_event_id=event)["reason"] == "message_limit"


def test_rollback(sessions):
    with sessions.begin() as db:
        db.execute(text("""CREATE TRIGGER fail BEFORE INSERT ON lead_activities
            WHEN NEW.kind = 'routing' BEGIN SELECT RAISE(ABORT, 'failed'); END"""))
    with pytest.raises(IntegrityError):
        route_lead(sessions, 1)
    with sessions() as db:
        assert db.get(Lead, 1).status == S.SCORED
    assert not history(sessions)


def test_new_lead_and_closed_are_ineligible(sessions):
    with sessions.begin() as db:
        db.add(Lead(source="demo"))
        db.get(Lead, 1).status = S.CLOSED
    with pytest.raises(ValueError):
        route_lead(sessions, 2)
    assert route_lead(sessions, 1)["action"] == "blocked"


def test_stop_in_unrelated_text(sessions):
    reply(sessions, "demo", "We need to stop losing leads")
    assert route_lead(sessions, 1)["action"] == "consultation"


def test_explicit_sensitive_flag(sessions):
    assert route_lead(sessions, 1, sensitive_case=True)["action"] == "handover"
