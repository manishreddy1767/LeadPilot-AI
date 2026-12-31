"""Release checks derived from live failures, with no provider calls."""
from unittest.mock import Mock

import pytest

from evaluation.run import load_cases, submission
from src.database import create_db_engine, init_db
from src.graph.workflow import build_graph
from src.models.crm import Lead, LeadScore, LeadStatus, WebhookEvent
from src.models.qualification import Extraction
from src.services.routing import route_lead
from src.services.scoring import evaluate


def grounded(message, **values):
    facts = Extraction(**{**dict.fromkeys(Extraction.model_fields), **values}).grounded(message)
    assert all(value in message for value in facts.values())
    return facts


@pytest.mark.parametrize("text,quote,points", [
    ("Je souhaite une formation demain pour 500 EUR.", "demain", 25),
    ("Necesito software mañana por $950.", "mañana", 25),
    ("Busco software en 6 meses.", "6 meses", 5),
    ("Début dans 2 mois.", "2 mois", 15),
    ("Entrega en 2 semanas.", "2 semanas", 25),
    ("Entscheidung in 3 Tagen.", "3 Tagen", 25),
    ("Launch in 90 days.", "90 days", 15),
])
def test_source_timing(text, quote, points):
    facts = grounded(text)
    assert facts == {"timeline": quote}
    assert evaluate(facts).signals["timeline"].points == points


@pytest.mark.parametrize("text,quote", [
    ("Maybe next month or maybe never.", "next month"),
    ("Pas demain.", "demain"),
    ("Quizás mañana.", "mañana"),
    ("Je souhaite un devis demain ou dans 2 mois.", "demain"),
    ("Need 5 years of experience.", "5 years"),
    ("Prefiero por la mañana.", "mañana"),
])
def test_ambiguous_timing(text, quote):
    assert not grounded(text, timeline=quote)


def test_explicit_quotes_only():
    msg = "I need migration in 6 months for $500."
    assert grounded(msg, need="I need migration in 6 months", budget="$500",
                    company="Made up", decision_maker="CEO") == {
        "need": "migration", "timeline": "6 months", "budget": "$500",
    }
    assert not grounded("We need a 2 year warranty.")
    assert not grounded("Ask the owner about rates.")


@pytest.fixture
def sessions(tmp_path):
    engine = create_db_engine(f"sqlite:///{tmp_path.as_posix()}/regression.db")
    try:
        yield init_db(engine)
    finally:
        engine.dispose()


def test_v2_hot_and_cold_gate(sessions):
    model = Mock()
    graph = build_graph(sessions, model=model)
    recovered = 0
    for case in load_cases():
        if case["label"] not in {"Hot", "Cold"}:
            continue
        fields = case["scripted"]
        if case["id"] == 33:
            fields = {"need": "Only browsing", "timeline": "timeline", "budget": "$0"}
        model.invoke.return_value = {**dict.fromkeys(Extraction.model_fields), **fields}
        result = graph.invoke(submission(case))
        if case["label"] == "Cold":
            assert result["action"] in {"park", "handover"}
            assert "message" not in result
            if case["id"] == 33:
                assert result["action"] == "park"
        else:
            recovered += result["score"] == LeadScore.HOT
            if case["id"] == 14:
                assert result["action"] == "consultation"
    assert "shortest complete" in model.invoke.call_args_list[0].args[0][0].content
    assert recovered >= 14  # Earlier live v2 recall was 14 of 15.


@pytest.mark.parametrize("message", ["Only browsing.", "I have no current need.", "Solo mirando"])
def test_outdated_warm_record_cannot_override_low_intent(sessions, message):
    with sessions.begin() as db:
        lead = Lead(source="demo", qualification={"need": "trial"})
        db.add(lead)
        db.flush()
        lead.status = LeadStatus.QUALIFYING
        db.flush()
        lead.status, lead.score, lead.confidence = LeadStatus.SCORED, LeadScore.WARM, 1.0
        db.add(WebhookEvent(source="demo", idempotency_key="example", lead_id=lead.id,
                            payload={"message": message}))
    action = route_lead(sessions, 1)
    assert action["action"] == "handover" and "message" not in action
