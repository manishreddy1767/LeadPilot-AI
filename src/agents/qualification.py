import json
import os
import re
from pathlib import Path

from dotenv import load_dotenv
from langchain_core.exceptions import OutputParserException
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from pydantic import ValidationError
from sqlalchemy import select

from src.models.crm import Lead, LeadActivity, LeadStatus, WebhookEvent
from src.models.qualification import Extraction
from src.services.contact_policy import injection, opted_out, sensitive
from src.utils.audit import audit, on_commit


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
    return model.with_structured_output(Extraction, method="json_schema").with_config(
        metadata={"model_version": os.environ["GEMINI_MODEL"]}
    )


def extract(message: str, model=None, *, webhook_id=None, prompt_version=VERSION) -> dict:
    if prompt_version not in {"v1", "v2"}:
        raise ValueError("Unknown qualification prompt")
    if opted_out(message) or sensitive(message):
        audit("model_skipped", webhook_id=webhook_id, reason="policy")
        return {}
    if not message.strip():
        return {}
    if len(message) > 10000:
        raise QualificationError("Message too long")
    if model is None:
        model = gemini()
    config = getattr(model, "config", None)
    metadata = config.get("metadata", {}) if isinstance(config, dict) else {}
    version = metadata.get("model_version") if isinstance(metadata, dict) else None
    if not isinstance(version, str) or not re.fullmatch(r"(?:models/)?gemini-[\w.-]{1,64}", version):
        version = "injected"
    context = dict(webhook_id=webhook_id, prompt_version=prompt_version, model_version=version)
    prompt = (PROMPTS / f"qualification.{prompt_version}.txt").read_text(encoding="utf-8")
    data = HumanMessage(content=json.dumps({"message": message}))
    for attempt in range(3):
        try:
            response = model.invoke([SystemMessage(content=prompt), data])
            if isinstance(response, str):
                parsed = Extraction.model_validate_json(response)
            else:
                parsed = Extraction.model_validate(response)
            facts = parsed.grounded(message)
            audit("model_output", **context, attempt=attempt+1, fields=sorted(facts),
                  discarded=len(parsed.model_dump(exclude_none=True)) - len(facts))
            return facts
        except (ValidationError, OutputParserException):
            audit("error", **context, stage="model", code="invalid_output", attempt=attempt+1)
            if attempt == 0:
                prompt += (PROMPTS / f"qualification-repair.{VERSION}.txt").read_text(encoding="utf-8")
    raise QualificationError("Invalid extraction after three attempts")


def eligible(lead):
    if not lead or lead.status not in {LeadStatus.NEW, LeadStatus.QUALIFYING}:
        raise QualificationError("Expected a linked New or Qualifying lead")


def qualify_event(sessions, event_id: int, *, model=None, prompt_version=VERSION) -> dict:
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
        suppressed = lead.qualification.get("opted_out")

    # Keep recognized sensitive text out of model input.
    if suppressed or opted_out(message):
        with sessions.begin() as db:
            lead = db.get(Lead, lead_id)
            eligible(lead)
            lead.status = LeadStatus.OPTED_OUT
            on_commit(db, "action", lead_id=lead_id, action="opt_out")
        raise QualificationError("Opted out")
    if sensitive(message):
        audit("model_skipped", webhook_id=event_id,
              reason="injection" if injection(message) else "sensitive")
        extracted = {"sensitive": True}
    else:
        extracted = extract(message, model, webhook_id=event_id, prompt_version=prompt_version)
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
        if facts.get("sensitive"):
            questions = []
        on_commit(db, "qualified", lead_id=lead_id, webhook_id=event_id,
                  prompt_version=prompt_version, questions=len(questions))
        lead.status = LeadStatus.QUALIFYING
        lead.qualification = facts
        # Advance the optimistic lock even if this message supplied no new fields.
        lead.version += 1
        db.add(LeadActivity(lead_id=lead_id, kind="qualification", details={
            "webhook_id": event_id, "prompt_version": prompt_version, "questions": questions,
        }))
        return {"facts": facts, "questions": questions}
