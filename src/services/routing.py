"""Local simulation only. Each routing activity is one persisted decision."""

import re

from sqlalchemy import func, select, text

from src.models.crm import FollowUp, Lead, LeadActivity, LeadScore, LeadStatus, WebhookEvent
from src.services.contact_policy import opted_out, sensitive
from src.utils.audit import on_commit
from src.services.evidence import low_intent


MAX_MESSAGES = 3
LINK = "[MEETING_LINK]"


def warm_message(lead):
    name = lead.name or lead.qualification.get("name")
    greeting = "Hello"
    if isinstance(name, str) and re.fullmatch(r"[^\W\d_]{1,30}(?: [^\W\d_]{1,30})?", name):
        greeting = f"Hi {name.split()[0]}"
    need = str(lead.qualification.get("need", "")).lower()
    topic = next((word for word in ("demo", "quote", "consultation", "trial")
                  if re.search(rf"\b{word}\b", need)), None)
    subject = f"your {topic} request" if topic else f"your {lead.source} inquiry" if (
        lead.source in {"instagram", "website"}
    ) else "your inquiry"
    return f"{greeting}, thanks for {subject}. What would you like to explore next?"


def route_lead(sessions, lead_id: int, *, reply_event_id: int | None = None,
               sensitive_case: bool = False) -> dict:
    with sessions.begin() as db:
        # Acquire SQLite's writer lock before reading history or counting messages.
        db.execute(text("UPDATE leads SET version = version WHERE id = :id"), {"id": lead_id})
        lead = db.get(Lead, lead_id)
        if not lead:
            raise ValueError("Unknown lead")
        if lead.status in {LeadStatus.OPTED_OUT, LeadStatus.CLOSED, LeadStatus.HANDED_OVER}:
            return {"action": "blocked", "reason": lead.status.value}
        if lead.status not in {LeadStatus.SCORED, LeadStatus.FOLLOW_UP_SENT} or not lead.score:
            raise ValueError("Expected a scored lead")

        history = [a.details for a in lead.activities if a.kind == "routing"]
        events = db.scalars(select(WebhookEvent).filter_by(lead_id=lead_id)
                            .order_by(WebhookEvent.id)).all()
        messages = {e.id: e.payload.get("message") or "" for e in events}
        latest = events[-1].id if events else 0

        def record(action, reason, message=None):
            data = dict(action=action, reason=reason, reply_event_id=reply_event_id,
                        latest_event_id=latest, simulated=True)
            if message:
                data["message"] = message
                lead.status = LeadStatus.FOLLOW_UP_SENT
            on_commit(db, "action", lead_id=lead.id, action=action, reason=reason,
                      simulated=True, has_message=bool(message))
            db.add(LeadActivity(lead_id=lead_id, kind="routing", details=data))
            return data

        if any(map(opted_out, messages.values())) or lead.qualification.get("opted_out"):
            lead.status = LeadStatus.OPTED_OUT
            return record("blocked", "opted_out")

        report = next((a.details for a in reversed(lead.activities) if a.kind == "scoring"), {})
        reason = None
        if (sensitive_case or lead.qualification.get("sensitive")
                or sensitive(lead.qualification.get("need")) or any(map(sensitive, messages.values()))):
            reason = "sensitive"
        elif lead.score != LeadScore.COLD and (
            low_intent(lead.qualification.get("need")) or any(map(low_intent, messages.values()))
        ):
            reason = "conflicting_intent"
        elif lead.confidence is None or lead.confidence < 0.8:
            reason = "low_confidence"
        elif report.get("needs_review"):
            reason = "review_required"
        if reason:
            lead.status = LeadStatus.HANDED_OVER
            return record("handover", reason)

        if any(a["reply_event_id"] == reply_event_id for a in history):
            return {"action": "duplicate"}
        if reply_event_id is not None:
            if (not history or lead.score != LeadScore.HOT or reply_event_id not in messages
                    or reply_event_id <= history[-1]["latest_event_id"]
                    or reply_event_id != latest or not messages[reply_event_id].strip()):
                raise ValueError("Expected a new linked reply to a Hot conversation")

        if lead.score == LeadScore.COLD:
            return record("park", "cold")

        prior = db.scalar(select(func.count()).select_from(FollowUp).where(
            FollowUp.lead_id == lead_id, FollowUp.sent_at.is_not(None)
        ))
        if prior + sum("message" in a for a in history) >= MAX_MESSAGES:
            return record("blocked", "message_limit")
        if lead.score == LeadScore.WARM:
            return record("follow_up", "warm", warm_message(lead))
        if reply_event_id is None:
            return record("consultation", "hot", "Would you like a consultation booking link?")
        reply = messages[reply_event_id].strip().lower().rstrip(".!")
        if reply in {"yes", "yes please", "send the link", "please resend", "resend", "sure"}:
            return record("booking_link", "requested",
                          f"Consultation link: {LINK}. This placeholder does not confirm a booking.")
        return record("park", "no_explicit_request")
