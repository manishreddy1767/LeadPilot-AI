from datetime import UTC, datetime
from enum import StrEnum

from sqlalchemy import JSON, CheckConstraint, Enum, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.ext.mutable import MutableDict
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utc_now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


class Base(DeclarativeBase):
    pass


class Record(Base):
    __abstract__ = True

    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(default=utc_now)


class LeadStatus(StrEnum):
    NEW = "New"
    QUALIFYING = "Qualifying"
    SCORED = "Scored"
    FOLLOW_UP_SENT = "Follow-up Sent"
    HANDED_OVER = "Handed Over"
    CLOSED = "Closed"
    OPTED_OUT = "Opted-out"


class LeadScore(StrEnum):
    HOT = "Hot"
    WARM = "Warm"
    COLD = "Cold"


def enum_column(kind):
    return Enum(kind, values_callable=lambda cls: [v.value for v in cls],
                create_constraint=True, validate_strings=True)


class Lead(Record):
    __tablename__ = "leads"
    __table_args__ = (
        CheckConstraint("length(trim(source)) > 0"),
        CheckConstraint("confidence BETWEEN 0 AND 1"),
        CheckConstraint("email IS NULL OR length(trim(email)) > 0"),
        CheckConstraint("phone IS NULL OR length(trim(phone)) > 0"),
        Index("ix_lead_phone", "phone"),
    )

    source: Mapped[str]
    name: Mapped[str | None]
    email: Mapped[str | None] = mapped_column(String(collation="NOCASE"), index=True)
    phone: Mapped[str | None]
    qualification: Mapped[dict] = mapped_column(MutableDict.as_mutable(JSON), default=dict)
    score: Mapped[LeadScore | None] = mapped_column(enum_column(LeadScore))
    scoring_reason: Mapped[str | None]
    confidence: Mapped[float | None]
    status: Mapped[LeadStatus] = mapped_column(
        enum_column(LeadStatus), default=LeadStatus.NEW, active_history=True
    )
    owner: Mapped[str | None]
    updated_at: Mapped[datetime] = mapped_column(default=utc_now, onupdate=utc_now)
    version: Mapped[int] = mapped_column(default=1)
    __mapper_args__ = {"version_id_col": version}

    activities: Mapped[list["LeadActivity"]] = relationship(
        back_populates="lead", order_by="LeadActivity.id", cascade="all, delete-orphan"
    )


class LeadActivity(Record):
    __tablename__ = "lead_activities"
    __table_args__ = (CheckConstraint("length(trim(kind)) > 0"),)

    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id", ondelete="CASCADE"), index=True)
    lead: Mapped[Lead] = relationship(back_populates="activities")
    kind: Mapped[str]
    details: Mapped[dict] = mapped_column(JSON, default=dict)


class WebhookEvent(Record):
    __tablename__ = "webhook_events"
    __table_args__ = (
        UniqueConstraint("source", "idempotency_key"),
        CheckConstraint("length(trim(source)) > 0 AND length(trim(idempotency_key)) > 0"),
    )

    source: Mapped[str]
    idempotency_key: Mapped[str]
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    lead_id: Mapped[int | None] = mapped_column(ForeignKey("leads.id", ondelete="SET NULL"))
    processed_at: Mapped[datetime | None]


class FollowUp(Record):
    __tablename__ = "follow_ups"
    __table_args__ = (CheckConstraint("length(trim(channel)) > 0"),)

    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id", ondelete="CASCADE"), index=True)
    channel: Mapped[str]
    scheduled_at: Mapped[datetime] = mapped_column(index=True)
    sent_at: Mapped[datetime | None]


class ErrorQueue(Record):
    __tablename__ = "error_queue"
    __table_args__ = (
        CheckConstraint("attempts >= 0"),
        CheckConstraint("length(trim(message)) > 0"),
    )

    lead_id: Mapped[int | None] = mapped_column(ForeignKey("leads.id", ondelete="SET NULL"))
    webhook_id: Mapped[int | None] = mapped_column(ForeignKey("webhook_events.id", ondelete="SET NULL"))
    message: Mapped[str]
    attempts: Mapped[int] = mapped_column(default=0)
    retry_at: Mapped[datetime | None]
    resolved_at: Mapped[datetime | None]
