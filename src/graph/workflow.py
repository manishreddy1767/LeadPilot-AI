"""One invocation per normalized channel submission. CRM rows are checkpoints."""

from time import sleep
from typing import Literal, Protocol

from langgraph.graph import END, START, StateGraph
from pydantic import ValidationError
from sqlalchemy import select, text
from sqlalchemy.exc import OperationalError, SQLAlchemyError
from typing_extensions import TypedDict

from src.agents.qualification import VERSION, qualify_event
from src.models.crm import ErrorQueue, Lead, LeadScore, LeadStatus, WebhookEvent, utc_now
from src.models.webhooks import InstagramSubmission, Submission
from src.services.ingestion import EventConflict, ingest
from src.services.routing import route_lead
from src.services.scoring import score_lead
from src.utils.audit import audit, on_commit
from src.graph.tracing import instrument


class Model(Protocol):
    def invoke(self, messages: list) -> object: ...


class WorkflowInput(TypedDict):
    source: Literal["website", "instagram"]
    payload: dict


class WorkflowResult(TypedDict, total=False):
    webhook_id: int
    lead_id: int | None
    status: LeadStatus
    score: LeadScore | None
    action: str
    reason: str
    message: str
    failed_stage: str


class State(WorkflowInput, WorkflowResult, total=False):
    reply_event_id: int | None
    next_stage: str


def build_graph(sessions, *, model: Model, prompt_version=VERSION):
    """Inject a structured model explicitly. No automatic Gemini client creation."""
    if prompt_version not in {"v1", "v2"}:
        raise ValueError("Unknown qualification prompt")
    if model is None:
        raise ValueError("Provide a model or an offline mock")

    def capture(state: State):
        source = state["source"]
        if source not in {"instagram", "website"}:
            return {"action": "rejected", "reason": "invalid_source", "next_stage": END}
        schema = InstagramSubmission if source == "instagram" else Submission
        try:
            item = schema.model_validate(state["payload"])
        except ValidationError:
            return {"action": "rejected", "reason": "invalid_payload", "next_stage": END}
        with sessions.begin() as db:
            result = ingest(db, source, item)
            event = db.scalars(select(WebhookEvent).filter_by(
                source=source, idempotency_key=item.event_id
            )).one()
            output = {"webhook_id": event.id, "lead_id": event.lead_id}
            if not event.lead_id:
                return dict(output, action="review", reason=result.get("reason", "unlinked"))
            lead = db.get(Lead, event.lead_id)
            output.update(status=lead.status, score=lead.score)
            if lead.status in {LeadStatus.NEW, LeadStatus.QUALIFYING}:
                return dict(output, next_stage="qualify")
            if lead.status in {LeadStatus.CLOSED, LeadStatus.HANDED_OVER, LeadStatus.OPTED_OUT}:
                return dict(output, action="blocked", reason=lead.status.value)

            last = next((a.details for a in reversed(lead.activities) if a.kind == "routing"), None)
            if (last and lead.score == LeadScore.HOT and item.message
                    and event.id > last["latest_event_id"]
                    and event.id == db.scalar(select(WebhookEvent.id).filter_by(
                        lead_id=lead.id).order_by(WebhookEvent.id.desc()).limit(1))):
                output["reply_event_id"] = event.id
            return dict(output, next_stage="route")

    def qualify(state: State):
        qualify_event(sessions, state["webhook_id"], model=model, prompt_version=prompt_version)
        return {"status": LeadStatus.QUALIFYING, "next_stage": "score_lead"}

    def score(state: State):
        report = score_lead(sessions, state["lead_id"])
        return {"status": LeadStatus.SCORED, "score": report.score, "next_stage": "route"}

    def route(state: State):
        result = route_lead(sessions, state["lead_id"], reply_event_id=state.get("reply_event_id"))
        with sessions() as db:
            status = db.get(Lead, state["lead_id"]).status
        return {**result, "status": status, "next_stage": "finish"}

    def guarded(name, operation):
        def run(state: State):
            for attempt in range(3):
                try:
                    result = operation(state)
                    if result.get("action") in {"blocked", "rejected", "duplicate"}:
                        audit("workflow", stage=name, action=result["action"],
                              webhook_id=result.get("webhook_id", state.get("webhook_id")))
                    return result
                except EventConflict:
                    return {"action": "rejected", "reason": "event_conflict", "next_stage": END}
                except (OperationalError, TimeoutError, ConnectionError):
                    audit("error", stage=name, code="transient", attempt=attempt+1,
                          retry=attempt < 2, webhook_id=state.get("webhook_id"))
                    if attempt < 2:
                        sleep(0.05 * 2 ** attempt)
                        continue
                    break
                except Exception:
                    audit("error", stage=name, code="failed", webhook_id=state.get("webhook_id"))
                    break
            return {"failed_stage": name, "next_stage": "failure", "action": "error"}
        return run

    def failure(state: State):
        if "webhook_id" not in state:
            return {"reason": "capture_failed"}
        try:
            with sessions.begin() as db:
                # Serialize repeated failed deliveries just like routing decisions.
                db.execute(text("UPDATE webhook_events SET id=id WHERE id=:id"),
                           {"id": state["webhook_id"]})
                key = dict(webhook_id=state["webhook_id"], resolved_at=None,
                           message="workflow:" + state["failed_stage"])
                row = db.scalar(select(ErrorQueue).filter_by(**key))
                on_commit(db, "queue", webhook_id=state["webhook_id"], stage=state["failed_stage"])
                if row:
                    row.attempts += 1
                else:
                    db.add(ErrorQueue(**key, lead_id=state["lead_id"], attempts=1))
        except SQLAlchemyError:
            audit("error", stage="queue", code="unavailable")
            return {"reason": "queue_unavailable"}
        return {"reason": "queued_for_review"}

    def finish(state: State):
        with sessions.begin() as db:
            for row in db.scalars(select(ErrorQueue).filter_by(
                webhook_id=state["webhook_id"], resolved_at=None
            ).where(ErrorQueue.message.startswith("workflow:"))):
                row.resolved_at = utc_now()
                on_commit(db, "resolved", webhook_id=state["webhook_id"])
        return {"next_stage": END}

    graph = StateGraph(State, input_schema=WorkflowInput, output_schema=WorkflowResult)
    graph.add_edge(START, "capture")
    for name, operation, targets in [
        ("capture", capture, ["qualify", "route", "finish", END]),
        ("qualify", qualify, ["score_lead"]),
        ("score_lead", score, ["route"]),
        ("route", route, ["finish"]),
        ("finish", finish, [END]),
    ]:
        graph.add_node(name, instrument(name, guarded(name, operation)))
        graph.add_conditional_edges(name, choose_next, targets + ["failure"])
    graph.add_node("failure", instrument("failure", failure))

    graph.add_edge("failure", END)

    return graph.compile()


def choose_next(state: State) -> str:
    return state.get("next_stage", "finish")
