"""Structured, data-minimized events. Never serialize request or exception objects."""
import json
import logging
from datetime import UTC, datetime

from sqlalchemy import event

from src.database import CRMSession


logger = logging.getLogger("leadpilot.audit")
logger.setLevel(logging.INFO)
if not logger.handlers:
    logger.addHandler(logging.StreamHandler())


def audit(kind, **metadata):
    record = {"at": datetime.now(UTC).isoformat(), "event": kind, **metadata}
    logger.info(json.dumps(record, separators=(",", ":")))


def on_commit(db, kind, **metadata):
    db.info.setdefault("audit", []).append((kind, metadata))


@event.listens_for(CRMSession, "after_commit")
def committed(db):
    for kind, metadata in db.info.pop("audit", []):
        audit(kind, **metadata)


@event.listens_for(CRMSession, "after_rollback")
def rolled_back(db):
    if db.info.pop("audit", []):
        audit("rollback")
