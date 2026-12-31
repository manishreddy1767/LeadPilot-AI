import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from src.main import create_app
from src.models.crm import ErrorQueue, Lead, LeadActivity, WebhookEvent


def sample(name):
    return json.loads((Path(__file__).parent / "fixtures" / f"{name}.json").read_text())


IG = "/webhooks/instagram"
WEB = "/webhooks/website"


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(f"sqlite:///{tmp_path.as_posix()}/test.db")) as api:
        yield api


def test_cross_channel(client):
    first = client.post(IG, json=sample("instagram")).json()
    assert first["status"] == "created"
    second = client.post(WEB, json=sample("website")).json()
    assert second == {"lead_id": first["lead_id"], "status": "matched"}
    phone = {"event_id": "phone", "phone": "12025550101"}
    assert client.post(IG, json=phone).json() == second
    with client.app.state.sessions() as db:
        lead = db.scalars(select(Lead)).one()
        assert (lead.name, lead.source) == ("Alex Example", "instagram")
        assert (lead.email, lead.phone) == ("alex@example.invalid", "+12025550101")
        assert [a.details["source"] for a in lead.activities if a.kind == "webhook_received"] == [
            "instagram", "website", "instagram"
        ]
        events = db.scalars(select(WebhookEvent)).all()
        assert len(events) == 3
        assert all(e.processed_at and e.lead_id == lead.id for e in events)


def test_concurrent_retries(client):
    def send(i):
        return client.post(WEB, json={**sample("website"), "event_id": str(i)}).json()["status"]

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert sorted(pool.map(send, [1, 2, 1, 2])) == ["created", "duplicate", "duplicate", "matched"]
    with client.app.state.sessions() as db:
        assert len(db.scalars(select(Lead)).one().activities) == 3


def test_ambiguous_and_conflicting_contacts(client):
    with client.app.state.sessions.begin() as db:
        db.add_all([Lead(source="demo", email="alex@example.invalid"),
                    Lead(source="demo", phone="+12025550101", email="second@example.invalid")])
    for i, email in enumerate(("alex@example.invalid", "other@example.invalid")):
        payload = {**sample("website"), "event_id": str(i), "email": email}
        assert client.post(WEB, json=payload).json()["reason"] == "ambiguous_contact"
    with client.app.state.sessions() as db:
        assert len(db.scalars(select(ErrorQueue)).all()) == 2
        assert len(db.scalars(select(Lead)).all()) == 2
        assert all(a.kind == "created" for a in db.scalars(select(LeadActivity)))


def test_missing_contact_and_batch_retry(client):
    delivery = {"sender": {"id": "demo"}, "message": {"mid": "a", "text": "Hello"}}
    batch = {"object": "instagram", "entry": [{"messaging": [
        delivery, {**delivery, "message": {"mid": "b", "is_echo": True}}
    ]}]}
    assert client.post(IG, json=batch).json()["results"] == [
        {"status": "review", "reason": "missing_contact"}
    ]
    assert client.post(IG, json=batch).json()["results"][0]["status"] == "duplicate"
    with client.app.state.sessions() as db:
        assert db.scalar(select(Lead)) is None
        event = db.scalars(select(WebhookEvent)).one()
        assert event.payload["sender_id"] == "demo"
        assert db.scalars(select(ErrorQueue)).one().webhook_id == event.id


def test_reused_key(client):
    payload = sample("website")
    assert client.post(WEB, json=payload).status_code == 200
    payload["email"] = "other@example.invalid"
    assert client.post(WEB, json=payload).status_code == 409
    with client.app.state.sessions() as db:
        assert db.scalars(select(Lead)).one().email == "alex@example.invalid"


@pytest.mark.parametrize("field", [{"event_id": " "}, {"email": "broken"}, {"phone": "abc"}])
def test_invalid(client, field):
    response = client.post(WEB, json={**sample("website"), **field})
    assert response.status_code == 422
    assert response.json() == {"detail": "Invalid webhook payload"}


def test_database_failure_and_retry(client):
    sessions = client.app.state.sessions
    with sessions.begin() as db:
        db.execute(text("""CREATE TRIGGER fail BEFORE INSERT ON lead_activities
            BEGIN SELECT RAISE(ABORT, 'private failure'); END"""))
    response = client.post(WEB, json=sample("website"))
    assert response.status_code == 503
    assert response.json() == {"detail": "CRM unavailable"}
    with sessions.begin() as db:
        assert db.scalar(select(Lead)) is None
        assert db.scalar(select(WebhookEvent)) is None
        db.execute(text("DROP TRIGGER fail"))
    assert client.post(WEB, json=sample("website")).json()["status"] == "created"


def test_instagram_contact_message(client):
    lead_id = client.post(WEB, json=sample("website")).json()["lead_id"]
    batch = {"object": "instagram", "entry": [{"messaging": [{
        "sender": {"id": "demo"}, "message": {"mid": "msg", "text": "Alex@example.invalid"}
    }]}]}
    assert client.post(IG, json=batch).json()["results"] == [
        {"status": "matched", "lead_id": lead_id}
    ]


def test_rate_window_and_replay(tmp_path, monkeypatch):
    now = [100.0]
    monkeypatch.setattr("src.main.monotonic", lambda: now[0])
    with TestClient(create_app(f"sqlite:///{tmp_path.as_posix()}/limits.db", limit_per_minute=1)) as api:
        assert api.post(WEB, json=sample("website")).json()["status"] == "created"
        blocked = api.post(IG, json=sample("instagram"))
        assert blocked.status_code == 429 and blocked.headers["Retry-After"] == "60"
        now[0] += 60
        assert api.post(WEB, json=sample("website")).json()["status"] == "duplicate"
        with api.app.state.sessions() as db:
            assert db.scalars(select(WebhookEvent)).one().source == "website"


def test_batch_rate_bound(client):
    delivery = {"sender": {"id": "demo"}, "message": {"mid": "a", "text": "Hello"}}
    batch = {"object": "instagram", "entry": [{"messaging": [delivery] * 51}]}
    assert client.post(IG, json=batch).status_code == 413
    with client.app.state.sessions() as db:
        assert db.scalar(select(WebhookEvent)) is None
