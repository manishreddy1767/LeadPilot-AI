import os
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import Engine, create_engine, event, inspect
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

from src.models.crm import Base, Lead, LeadActivity, LeadStatus


class CRMSession(Session):
    pass


S = LeadStatus
TRANSITIONS = {
    S.NEW: {S.QUALIFYING, S.CLOSED, S.OPTED_OUT},
    S.QUALIFYING: {S.SCORED, S.CLOSED, S.OPTED_OUT},
    S.SCORED: {S.FOLLOW_UP_SENT, S.HANDED_OVER, S.CLOSED, S.OPTED_OUT},
    S.FOLLOW_UP_SENT: {S.HANDED_OVER, S.CLOSED, S.OPTED_OUT},
    S.HANDED_OVER: {S.CLOSED, S.OPTED_OUT},
    S.CLOSED: set(),
    S.OPTED_OUT: set(),
}


@event.listens_for(CRMSession, "before_flush")
def record_lead_changes(session, flush_context, instances):
    for lead in list(session.new) + list(session.dirty):
        if not isinstance(lead, Lead) or lead in session.deleted:
            continue
        state = inspect(lead)
        if state.pending:
            if state.attrs.status.history.added and lead.status != S.NEW:
                raise ValueError("Leads must start as New")
            lead.activities.append(LeadActivity(kind="created", details={"status": S.NEW}))
            continue

        changed = [
            col.key for col in state.mapper.column_attrs
            if state.attrs[col.key].history.has_changes()
        ]
        if not changed:
            continue
        details = {"fields": changed}
        if "status" in changed:
            previous = state.attrs.status.history.deleted[0]
            if lead.status not in TRANSITIONS[previous]:
                raise ValueError(f"Invalid lead transition from {previous} to {lead.status}")
            details.update(previous=previous, status=lead.status)
        session.add(LeadActivity(lead=lead, kind="updated", details=details))


def create_db_engine(url: str | None = None) -> Engine:
    if url is None:
        load_dotenv()
        url = os.getenv("DATABASE_URL", "sqlite:///data/leadpilot.db")
    config = make_url(url)
    if config.get_backend_name() != "sqlite":
        raise ValueError("Expected a SQLite URL")
    if config.database and config.database != ":memory:":
        Path(config.database).parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(config, connect_args={"autocommit": False})

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(connection, _):
        connection.autocommit = True
        connection.execute("PRAGMA foreign_keys=ON")
        connection.autocommit = False

    return engine


def init_db(engine: Engine) -> sessionmaker[CRMSession]:
    """Create missing tables. Use the returned factory's begin() for atomic writes."""
    Base.metadata.create_all(engine)
    return sessionmaker(engine, class_=CRMSession)
