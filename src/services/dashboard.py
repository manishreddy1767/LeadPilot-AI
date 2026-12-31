from datetime import timedelta

from sqlalchemy import select, text
from sqlalchemy.orm import selectinload

from src.models.crm import ErrorQueue, FollowUp, Lead, LeadActivity, LeadStatus as S, WebhookEvent, utc_now
from src.services.contact_policy import opted_out
from src.services.routing import warm_message
from src.services.scoring import evaluate
from src.utils.audit import on_commit

REASONS = ("Requested personal support", "Check qualification", "Sensitive inquiry", "Other review")
ELIGIBLE = {S.SCORED, S.FOLLOW_UP_SENT}


def handover(sessions, lead_id, version, reason, *, confirmed=False):
    if confirmed is not True or reason not in REASONS:
        raise ValueError("Confirmation and reason required")
    with sessions.begin() as db:
        db.execute(text("UPDATE leads SET version=version WHERE id=:id"), {"id": lead_id})
        lead = db.get(Lead, lead_id)
        if (not lead or lead.version != version or lead.status not in ELIGIBLE
                or lead.qualification.get("opted_out")):
            raise ValueError("Lead changed or ineligible")
        events = db.scalars(select(WebhookEvent).filter_by(lead_id=lead_id))
        if any(opted_out(e.payload.get("message")) for e in events):
            raise ValueError("Opt-out detected")
        lead.status = S.HANDED_OVER
        db.add(LeadActivity(lead_id=lead.id, kind="manual_handover",
                            details={"reason": reason, "source": "dashboard"}))
        on_commit(db, "action", lead_id=lead.id, action="manual_handover", reason=reason)


def snapshot(sessions):
    with sessions() as db:
        leads = db.scalars(select(Lead).options(selectinload(Lead.activities))
                           .order_by(Lead.updated_at.desc(), Lead.id.desc())).all()
        followups = db.scalars(select(FollowUp).order_by(FollowUp.scheduled_at)).all()
        errors = db.scalars(select(ErrorQueue).filter_by(resolved_at=None)).all()
        return leads, followups, errors


def review_reason(lead):
    if lead.status in {S.OPTED_OUT, S.CLOSED}:
        return ""
    for event in reversed(lead.activities):
        if event.kind == "manual_handover":
            return event.details["reason"]
        if event.kind == "routing" and event.details.get("action") == "handover":
            return event.details["reason"].replace("_", " ")
        if event.kind == "scoring":
            if event.details.get("needs_review"):
                return "Scoring review"
            break
    if lead.status == S.HANDED_OVER:
        return "Handed over"
    if lead.status in ELIGIBLE and (lead.confidence is None or lead.confidence < 0.8):
        return "Low confidence"
    return ""


def seed_demo(sessions):
    """Only called for the separate local demo database."""
    profiles = [
        dict(need="CRM demo", budget="$500", timeline="today", decision_maker="owner"),
        dict(need="Training", timeline="6 months", decision_maker="director"),
        dict(need="just browsing", budget="no budget", timeline="no timeline"),
        dict(need="Analytics", timeline="next week", budget="USD 800"),
        dict(need="Consultation", timeline="soon"),
    ]
    names = "Alex Mira Sam Noor Robin Leo Tara Max Isha Luca Kim Kai Nia Jules Remy".split()
    with sessions.begin() as db:
        db.execute(text("UPDATE leads SET version=version WHERE 0"))
        if db.scalar(select(Lead.id).limit(1)):
            return
        for i, name in enumerate(names):
            lead = Lead(source=("website", "instagram")[i % 2], name=name,
                        email=f"sample{i}@example.invalid", qualification=profiles[i % 5].copy())
            db.add(lead)
            db.flush()
            if i == 14:
                continue
            lead.status = S.QUALIFYING
            db.flush()
            if i == 13:
                continue
            report = evaluate(dict(lead.qualification, email=lead.email))
            lead.score, lead.confidence = report.score, report.confidence
            lead.scoring_reason = report.reason
            lead.status = S.SCORED
            db.add(LeadActivity(lead_id=lead.id, kind="scoring", details=report.model_dump(mode="json")))
            db.flush()
            if i in (0, 1):
                lead.status = S.FOLLOW_UP_SENT
                db.add(LeadActivity(lead_id=lead.id, kind="routing", details={
                    "simulated": True, "reply_event_id": None, "latest_event_id": 0,
                    "action": "follow_up" if i else "consultation",
                    "message": warm_message(lead) if i else "Would you like a consultation booking link?",
                }))
            elif i == 6:
                lead.status = S.FOLLOW_UP_SENT
                now = utc_now()
                db.add(FollowUp(lead_id=lead.id, channel="demo", scheduled_at=now, sent_at=now))
            elif i == 4:
                lead.status = S.HANDED_OVER
            elif i == 7:
                lead.status = S.CLOSED
            elif i == 8:
                lead.status = S.OPTED_OUT
            elif i in (3, 5):
                db.add(FollowUp(lead_id=lead.id, channel="demo",
                                scheduled_at=utc_now() + timedelta(days=i)))
        db.add(ErrorQueue(message="ambiguous_contact"))
