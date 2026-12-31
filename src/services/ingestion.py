from sqlalchemy import or_, select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from src.models.crm import ErrorQueue, Lead, LeadActivity, LeadStatus, WebhookEvent, utc_now
from src.models.webhooks import Submission
from src.services.contact_policy import opted_out
from src.utils.audit import audit, on_commit


class EventConflict(Exception):
    """The sender reused an event ID for different data."""


def match_lead(db: Session, item: Submission):
    filters = []
    if item.email:
        filters.append(Lead.email == item.email)
    if item.phone:
        filters.append(Lead.phone == item.phone)
    if not filters:
        return None, "missing_contact"

    matches = db.scalars(select(Lead).where(or_(*filters)).limit(2)).all()
    if not matches:
        return None, None
    lead = matches[0]
    if len(matches) > 1 or (
        item.email and lead.email and lead.email.lower() != item.email
    ) or (item.phone and lead.phone and lead.phone != item.phone):
        return None, "ambiguous_contact"
    return lead, None


def ingest(db: Session, source: str, item: Submission) -> dict:
    payload = item.model_dump()
    audit("input", channel=source if source in {"website", "instagram"} else "other",
          fields=[key for key in ("name", "email", "phone", "message") if payload.get(key)])
    # Claim the SQLite writer lock before looking up contacts, even for distinct IDs.
    claim = (
        insert(WebhookEvent)
        .values(source=source, idempotency_key=item.event_id, payload=payload)
        .on_conflict_do_nothing(index_elements=["source", "idempotency_key"])
        .returning(WebhookEvent)
    )
    event = db.scalar(claim)
    if event is None:
        existing = db.scalar(select(WebhookEvent).filter_by(
            source=source, idempotency_key=item.event_id
        ))
        if existing.payload != payload:
            audit("error", stage="capture", code="event_conflict")
            raise EventConflict
        on_commit(db, "capture", webhook_id=existing.id, lead_id=existing.lead_id, action="duplicate")
        return {"status": "duplicate", "lead_id": existing.lead_id}

    lead, reason = match_lead(db, item)
    if reason:
        on_commit(db, "capture", webhook_id=event.id, action="review", reason=reason)
        db.add(ErrorQueue(webhook_id=event.id, message=reason))
        return {"status": "review", "reason": reason}

    outcome = "matched" if lead else "created"
    if lead is None:
        lead = Lead(source=source)
        db.add(lead)
    lead.name = lead.name or item.name
    lead.email = lead.email or item.email
    lead.phone = lead.phone or item.phone
    db.flush()
    if (opted_out(item.message) or lead.qualification.get("opted_out")) and lead.status != LeadStatus.CLOSED:
        lead.status = LeadStatus.OPTED_OUT
    event.lead_id = lead.id
    event.processed_at = utc_now()
    db.add(LeadActivity(
        lead_id=lead.id, kind="webhook_received",
        details={"source": source, "webhook_id": event.id, "outcome": outcome},
    ))
    on_commit(db, "capture", webhook_id=event.id, lead_id=lead.id, action=outcome,
              opted_out=lead.status == LeadStatus.OPTED_OUT)
    return {"status": outcome, "lead_id": lead.id}
