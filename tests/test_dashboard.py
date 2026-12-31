import pytest
from streamlit.testing.v1 import AppTest

from src.database import create_db_engine, init_db
from src.models.crm import Lead, LeadStatus as S
from src.services.dashboard import REASONS, handover, seed_demo, snapshot


def test_safe_handover(tmp_path):
    engine = create_db_engine(f"sqlite:///{tmp_path.as_posix()}/test.db")
    sessions = init_db(engine)
    try:
        seed_demo(sessions)
        seed_demo(sessions)
        leads, _, _ = snapshot(sessions)
        assert len(leads) == 15
        for lead in leads:
            if lead.status not in {S.SCORED, S.FOLLOW_UP_SENT}:
                with pytest.raises(ValueError):
                    handover(sessions, lead.id, lead.version, REASONS[0], confirmed=True)
        lead = next(l for l in leads if l.status == S.SCORED)
        args = (sessions, lead.id, lead.version, REASONS[0])
        with pytest.raises(ValueError):
            handover(*args)
        with sessions.begin() as db:
            db.get(Lead, lead.id).owner = "Demo"
        with pytest.raises(ValueError):
            handover(*args, confirmed=True)
        with sessions() as db:
            assert db.get(Lead, lead.id).status == S.SCORED
    finally:
        engine.dispose()


def test_dashboard(tmp_path, monkeypatch):
    monkeypatch.setenv("LEADPILOT_DEMO_PATH", str(tmp_path / "demo.db"))
    app = AppTest.from_file("../streamlit_app.py", default_timeout=20).run()
    assert not app.exception
    assert app.metric[0].value == "15"
    app.sidebar.multiselect[0].set_value(["Hot"]).run()
    assert app.metric[0].value == app.metric[1].value
    app.sidebar.multiselect[0].set_value([]).run()
    for view in ("Follow-ups", "Evaluation", "Human review", "Lead details"):
        app.sidebar.selectbox[0].select(view).run()
        assert not app.exception
        assert app.dataframe
        if view == "Follow-ups":
            assert len(app.dataframe) == 2
    app.sidebar.text_input[0].set_value("Mira").run()
    app.button[0].click().run()
    assert app.warning
    app.main.selectbox[1].select(REASONS[0])
    app.checkbox[0].check()
    app.button[0].click().run()
    assert not app.exception and app.success
    assert not app.checkbox
    assert "manual handover" in app.dataframe[-1].value["Event"].tolist()
