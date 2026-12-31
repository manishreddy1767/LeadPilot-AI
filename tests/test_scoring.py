import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from src.database import create_db_engine, init_db
from src.models.crm import Lead, LeadActivity, LeadScore, LeadStatus
from src.services.scoring import evaluate, score_lead


FULL = dict(need="a CRM demo", timeline="next month", budget="USD 5,000",
            decision_maker="Pat approves", email="demo@example.invalid", phone="+12025550123")


def test_complete_and_reproducible():
    result = evaluate(FULL)
    assert result == evaluate(dict(reversed(list(FULL.items()))))
    assert result.points == sum(s.points for s in result.signals.values()) == 100
    assert result.score == LeadScore.HOT
    assert result.confidence == 1 and not result.needs_review
    assert FULL["phone"] not in result.reason and FULL["email"] not in result.reason


@pytest.mark.parametrize("facts,points,label", [
    ({}, 0, "Cold"),
    ({"need": "CRM"}, 30, "Cold"),
    ({"need": "CRM", "email": FULL["email"]}, 35, "Warm"),
    (dict(need="CRM", timeline="ASAP", phone=FULL["phone"]), 60, "Warm"),
    (dict(need="CRM", timeline="ASAP", phone=FULL["phone"], email=FULL["email"]), 65, "Hot"),
    (dict(need="CRM", budget="$10k", decision_maker="Owner"), 65, "Hot"),
    ({**FULL, "need": None}, 70, "Warm"),
])
def test_boundaries_and_review(facts, points, label):
    report = evaluate(facts)
    assert (report.points, report.score) == (points, label)
    assert report.needs_review


@pytest.mark.parametrize("value,points", [
    ("30 days", 25), ("in 31 days", 15), ("3 months", 15), ("91 days", 5),
    ("next year maybe", 0), ("not urgent", 0), ("-3 days", 0), ("soon", 0),
])
def test_timing(value, points):
    assert evaluate({"timeline": value}).points == points


@pytest.mark.parametrize("value", [None, False, [], " ", "N/A", "unknown", "TBD", "not sure"])
def test_placeholders(value):
    assert evaluate(dict.fromkeys(FULL, value)).points == 0


def test_negative_statements_and_invalid_contacts():
    result = evaluate(dict(need="no interest", budget="$0", timeline="never",
                           decision_maker="not the owner", phone="123", email="bad"))
    assert result.points == 0
    assert result.confidence == 0.4  # No interest and zero budget. Non-ownership does not rule out authority.
    assert result.needs_review


@pytest.fixture
def sessions(tmp_path):
    engine = create_db_engine(f"sqlite:///{tmp_path.as_posix()}/test.db")
    factory = init_db(engine)
    with factory.begin() as db:
        db.add(Lead(source="demo", email=FULL["email"], qualification={"need": "CRM"}))
    yield factory
    engine.dispose()


def test_persistence_and_transitions(sessions):
    with pytest.raises(ValueError):
        score_lead(sessions, 1)
    with sessions.begin() as db:
        db.get(Lead, 1).status = LeadStatus.QUALIFYING
    report = score_lead(sessions, 1)
    with pytest.raises(ValueError):
        score_lead(sessions, 1)
    with sessions() as db:
        lead = db.get(Lead, 1)
        assert lead.status == LeadStatus.SCORED and lead.score == LeadScore.WARM
        assert lead.confidence == 0.4 and lead.scoring_reason == report.reason
        activity = db.scalars(select(LeadActivity).filter_by(kind="scoring")).one()
        assert activity.details == report.model_dump(mode="json")
        assert activity.details["needs_review"] and activity.details["points"] == 35
        assert lead.owner is None


@pytest.mark.parametrize("status", [LeadStatus.CLOSED, LeadStatus.OPTED_OUT])
def test_terminal(sessions, status):
    with sessions.begin() as db:
        db.get(Lead, 1).status = status
    with pytest.raises(ValueError):
        score_lead(sessions, 1)


def test_rollback(sessions):
    with sessions.begin() as db:
        db.get(Lead, 1).status = LeadStatus.QUALIFYING
        db.execute(text("""CREATE TRIGGER fail BEFORE INSERT ON lead_activities
            WHEN NEW.kind = 'scoring' BEGIN SELECT RAISE(ABORT, 'failed'); END"""))
    with pytest.raises(IntegrityError):
        score_lead(sessions, 1)
    with sessions() as db:
        lead = db.get(Lead, 1)
        assert lead.status == LeadStatus.QUALIFYING and lead.score is None


def test_range_and_weak_authority():
    assert evaluate({"timeline": "1-3 months"}).points == 15
    assert evaluate({"timeline": "3 to 1 months"}).points == 0
    assert evaluate({"decision_maker": "I am gathering information"}).points == 0


def test_high_recall_without_authority():
    report = evaluate({**FULL, "decision_maker": None})
    assert report.score == LeadScore.HOT
    assert report.confidence == 0.8 and not report.needs_review


def test_negative_need_with_urgent_timing_stays_in_review():
    report = evaluate(dict(need="just browsing", budget="no budget", timeline="ASAP",
                           email="demo@example.invalid"))
    assert report.confidence == 0.8 and report.score == "Cold"
    assert report.needs_review
