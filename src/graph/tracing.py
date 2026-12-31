"""Opt-in, metadata-only LangSmith tracing. No graph state enters the exporter."""
import os
from contextvars import ContextVar
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import httpx
from dotenv import dotenv_values
from langsmith import tracing_context

from src.utils.audit import audit

ENV = Path(__file__).resolve().parents[2] / ".env"
HOSTS = {
    "https://api.smith.langchain.com",
    "https://eu.api.smith.langchain.com",
    "https://aws.api.smith.langchain.com",
}
_current = ContextVar("leadpilot_spans", default=None)


def span(name, start, outcome):
    uid = str(uuid4())
    return dict(id=uid, name=name, run_type="chain", inputs={}, outputs={"outcome": outcome},
                start_time=start.isoformat(), end_time=datetime.now(UTC).isoformat(),
                dotted_order=start.strftime("%Y%m%dT%H%M%S%fZ") + uid)


def instrument(name, operation):
    def run(state):
        spans = _current.get()
        if spans is None:
            return operation(state)
        start = datetime.now(UTC)
        outcome = "failed"
        try:
            result = operation(state)
            if result.get("action") != "error":
                outcome = "complete"
            return result
        finally:
            spans.append(span(name, start, outcome))
    return run


def export(config, root, children):
    endpoint = (config.get("LANGSMITH_ENDPOINT") or "https://api.smith.langchain.com").rstrip("/")
    if endpoint not in HOSTS or not config.get("LANGSMITH_API_KEY"):
        raise ValueError("Invalid LangSmith configuration")
    headers = {"x-api-key": config["LANGSMITH_API_KEY"]}
    if config.get("LANGSMITH_WORKSPACE_ID"):
        headers["x-tenant-id"] = config["LANGSMITH_WORKSPACE_ID"]
    with httpx.Client(base_url=endpoint, headers=headers, timeout=5, follow_redirects=False) as client:
        for run in [root, *children]:
            if run is not root:
                run["parent_run_id"] = root["id"]
                run["dotted_order"] = root["dotted_order"] + "." + run["dotted_order"]
            run["trace_id"] = root["id"]
            run["session_name"] = config.get("LANGSMITH_PROJECT") or "LeadPilot-AI"
            client.post("/runs", json=run).raise_for_status()


def invoke_workflow(graph, submission, *, offline=False):
    """Return the graph result even if the trace backend is unavailable."""
    config = {} if offline else {**dotenv_values(ENV), **os.environ}
    enabled = (config.get("LEADPILOT_TRACING") or "").lower() == "true"
    spans = []
    token = _current.set(spans if enabled else None)
    start = datetime.now(UTC)
    outcome = "failed"
    try:
        with tracing_context(enabled=False):
            result = graph.invoke(submission)
        outcome = "failed" if result.get("failed_stage") else "complete"
        return result
    finally:
        _current.reset(token)
        if enabled:
            root = span("LeadPilot.workflow", start, outcome)
            try:
                export(config, root, spans)
            except Exception:
                audit("error", stage="tracing", code="export_failed")
