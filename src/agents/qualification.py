import json
import os
from pathlib import Path

from dotenv import load_dotenv
from langchain_core.exceptions import OutputParserException
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from pydantic import ValidationError
from sqlalchemy import select

from src.models.crm import Lead, LeadActivity, LeadStatus, WebhookEvent
from src.models.qualification import Extraction
from src.services.contact_policy import sensitive


VERSION = "v1"
PROMPTS = Path(__file__).resolve().parents[2] / "prompts"
QUESTIONS = {
    "need": "What would you like help with?",
    "budget": "What budget range and currency do you have in mind?",
    "timeline": "When would you like to get started?",
    "decision_maker": "Who will approve this purchase?",
    "company": "Which company are you representing?",
    "location": "Where are you based?",
}


class QualificationError(Exception):
    pass


def gemini():
    load_dotenv()
    model = ChatGoogleGenerativeAI(
        model=os.environ["GEMINI_MODEL"], temperature=0, timeout=30, max_retries=1
    )
    return model.with_structured_output(Extraction, method="json_schema")


def extract(message: str, model=None) -> dict:
    if not message.strip():
        return {}
    if len(message) > 10000:
        raise QualificationError("Message too long")
    if model is None:
        model = gemini()
    prompt = (PROMPTS / f"qualification.{VERSION}.txt").read_text(encoding="utf-8")
    data = HumanMessage(content=json.dumps({"message": message}))
    for attempt in range(3):
        try:
            response = model.invoke([SystemMessage(content=prompt), data])
            if isinstance(response, str):
                parsed = Extraction.model_validate_json(response)
            else:
                parsed = Extraction.model_validate(response)
            return parsed.grounded(message)
        except (ValidationError, OutputParserException):
            if attempt == 0:
                prompt += (PROMPTS / f"qualification-repair.{VERSION}.txt").read_text(encoding="utf-8")
    raise QualificationError("Invalid extraction after three attempts")


def eligible(lead):
    if not lead or lead.status not in {LeadStatus.NEW, LeadStatus.QUALIFYING}:
        raise QualificationError("Expected a linked New or Qualifying lead")


def qualify_event(sessions, event_id: int, *, model=None) -> dict:
    """Process a CRM webhook row once. Never hold a transaction during inference."""
    with sessions() as db:
        event = db.get(WebhookEvent, event_id)
        if not event or not event.lead_id:
            raise QualificationError("Expected a linked event")
        lead_id = event.lead_id
        lead = db.get(Lead, lead_id)
        eligible(lead)
        history = db.scalars(select(LeadActivity).filter_by(
            lead_id=lead_id, kind="qualification"
        )).all()
        if any(row.details["webhook_id"] == event_id for row in history):
            return {"facts": dict(lead.qualification), "questions": []}
        asked = sum(len(row.details["questions"]) for row in history)
        version = lead.version
        message = event.payload.get("message") or ""

    # Keep recognized sensitive text out of model input.
    extracted = {"sensitive": True} if sensitive(message) else extract(message, model)
    with sessions.begin() as db:
        lead = db.get(Lead, lead_id)
        eligible(lead)
        if lead.version != version:
            raise QualificationError("Lead changed during extraction, retry")
        facts = dict(lead.qualification)
        for key, value in extracted.items():
            if not facts.get(key):
                facts[key] = value
        for key in ("name", "email", "phone"):
            if getattr(lead, key):
                facts[key] = getattr(lead, key)
        questions = [q for key, q in QUESTIONS.items() if not facts.get(key)][:max(0, 2 - asked)]
        lead.status = LeadStatus.QUALIFYING
        lead.qualification = facts
        # Advance the optimistic lock even if this message supplied no new fields.
        lead.version += 1
        db.add(LeadActivity(lead_id=lead_id, kind="qualification", details={
            "webhook_id": event_id, "prompt_version": VERSION, "questions": questions,
        }))
        return {"facts": facts, "questions": questions}
