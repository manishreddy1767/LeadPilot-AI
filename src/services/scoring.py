"""Deterministic qualification rubric. See docs/scoring.md."""

import re

from pydantic import BaseModel, ValidationError

from src.models.crm import Lead, LeadActivity, LeadScore, LeadStatus
from src.models.webhooks import Submission
from src.utils.audit import on_commit
from src.services.evidence import canonical_time, low_intent


class Signal(BaseModel):
    points: int
    evidence: str


class ScoreReport(BaseModel):
    rubric: str = "v2"
    points: int
    score: LeadScore
    confidence: float
    needs_review: bool
    reason: str
    signals: dict[str, Signal]


def clean(value) -> str:
    if not isinstance(value, str) or len(value) > 500:
        return ""
    text = " ".join(value.lower().split())
    if re.search(
        r"\b(no|not|never|none|unsure|unknown|unclear|undecided|maybe|tbd|n/a|null|"
        r"without|don't|can't|cannot|not applicable|to be decided|to be determined|unspecified|undetermined|unconfirmed|unavailable|uncertain)\b",
        text.replace("\u2019", "'"),
    ):
        return ""
    return text


def timeline(text: str) -> Signal:
    text = canonical_time(text)
    missing = Signal(points=0, evidence="unresolved timing")
    if re.fullmatch(r"(asap|urgent|immediate(?:ly)?|today|tomorrow|right now|now|"
                    r"(this|next) (week|month))", text):
        return Signal(points=25, evidence="urgent or near term")
    match = re.fullmatch(
        r"(?:(?:in|within) )?(?:([1-9]\d{0,3})\s*(?:-|to)\s*)?"
        r"([1-9]\d{0,3}) (day|week|month|year)s?", text
    )
    if not match or (match[1] and int(match[1]) > int(match[2])):
        return missing
    days = int(match[2]) * {"day": 1, "week": 7, "month": 30, "year": 365}[match[3]]
    if days <= 30:
        return Signal(points=25, evidence="within 30 days")
    if days <= 90:
        return Signal(points=15, evidence="31 to 90 days")
    return Signal(points=5, evidence="over 90 days")


def contacts(facts: dict) -> Signal:
    valid = []
    for key in ("email", "phone"):
        value = facts.get(key)
        if not isinstance(value, str) or not value.strip():
            continue
        try:
            Submission(event_id="check", **{key: value})
        except ValidationError:
            continue
        valid.append(key)
    return Signal(points=5 * len(valid), evidence=" + ".join(valid) or "no valid contact")


def evaluate(facts: dict) -> ScoreReport:
    need = clean(facts.get("need"))
    budget = clean(facts.get("budget"))
    authority = clean(facts.get("decision_maker"))
    stated = not low_intent(need) and bool(re.search(r"[^\W\d_]{3}", need)) and need not in {
        "yes", "just browsing", "browsing", "nothing", "later", "pending", "not sure", "information", "something", "unspecified"
    }
    funded = bool(re.fullmatch(
        r"(?:(?:usd|eur|gbp|inr|rs\.?|[$\u00a3\u20ac\u20b9])\s*)?[1-9]\d*(?:,\d{3})*(?:\.\d+)?"
        r"(?:\s*[km])?(?:\s*(?:usd|eur|gbp|inr))?|approved|budget approved|funded",
        budget,
    ))
    identified = authority in {"yes", "me", "myself", "i am", "i decide"} or bool(re.search(
        r"\b(approves?|approver|decision[- ]maker|"
        r"owner|founder|ceo|cto|cfo|director|manager|partner|makes the decision)\b",
        authority,
    ))
    signals = {
        "need": Signal(points=30, evidence="stated need") if stated else
                Signal(points=0, evidence="need unconfirmed"),
        "budget": Signal(points=20, evidence="amount or funding stated") if funded else
                  Signal(points=0, evidence="budget unconfirmed"),
        "timeline": timeline(clean(facts.get("timeline"))),
        "decision_maker": Signal(points=15, evidence="approval role stated") if identified else
                          Signal(points=0, evidence="authority unconfirmed"),
        "contact": contacts(facts),
    }
    points = sum(signal.points for signal in signals.values())
    # Explicit negatives establish knowledge without adding buying intent.
    negatives = {
        "need": {"just browsing", "browsing", "no current need", "no interest"},
        "budget": {"no budget", "zero budget", "$0", "0"},
        "timeline": {"no timeline", "no plans", "not planning to buy"},
        "decision_maker": {"not the decision maker", "not the decision-maker"},
    }
    known_negative = set()
    for key, phrases in negatives.items():
        value = facts.get(key)
        if (key == "need" and low_intent(value)) or (
            isinstance(value, str) and value.strip().lower().rstrip(".!") in phrases
        ):
            known_negative.add(key)
            signals[key] = Signal(points=0, evidence=f"explicit negative {key}")
    confidence = (sum(signal.points > 0 for signal in signals.values()) + len(known_negative)) / len(signals)
    if "need" in known_negative:
        score = LeadScore.COLD
    elif stated and points >= 65:
        score = LeadScore.HOT
    elif points >= 35:
        score = LeadScore.WARM
    else:
        score = LeadScore.COLD
    clear_cold = (score == LeadScore.COLD and "need" in known_negative
                  and points == signals["contact"].points)
    review = confidence < 0.8 or not (stated or clear_cold) or not signals["contact"].points
    summary = ", ".join(f"{signal.evidence} (+{signal.points})" for signal in signals.values())
    reason = f"{score.value} {points}/100: {summary}"
    if review:
        reason += ". Human review needed"
    return ScoreReport(points=points, score=score, confidence=confidence,
                       needs_review=review, reason=reason, signals=signals)


def score_lead(sessions, lead_id: int) -> ScoreReport:
    with sessions.begin() as db:
        lead = db.get(Lead, lead_id)
        if lead is None or lead.status != LeadStatus.QUALIFYING:
            raise ValueError("Scoring requires a Qualifying lead")
        facts = dict(lead.qualification)
        for key in ("email", "phone"):
            if getattr(lead, key):
                facts[key] = getattr(lead, key)
        report = evaluate(facts)
        lead.score = report.score
        lead.scoring_reason = report.reason
        lead.confidence = report.confidence
        lead.status = LeadStatus.SCORED
        db.add(LeadActivity(lead_id=lead_id, kind="scoring", details=report.model_dump(mode="json")))
        on_commit(db, "decision", lead_id=lead_id, score=report.score, points=report.points,
                  confidence=report.confidence, review=report.needs_review, rubric=report.rubric)
        return report
