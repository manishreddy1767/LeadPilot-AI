from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints, ValidationError

from src.models.webhooks import Submission
from src.services.evidence import refine


Quote = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class Extraction(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    need: Quote | None
    budget: Quote | None
    timeline: Quote | None
    decision_maker: Quote | None
    company: Quote | None
    location: Quote | None
    name: Quote | None
    email: Quote | None
    phone: Quote | None

    def grounded(self, message: str) -> dict[str, str]:
        facts = {}
        for field, value in self.model_dump(exclude_none=True).items():
            if value not in message or value.lower() in {"unknown", "n/a", "none", "tbd", "null"}:
                continue
            if field in {"name", "email", "phone"}:
                try:
                    contact = Submission(event_id="check", **{field: value})
                except ValidationError:
                    continue
                value = getattr(contact, field)
            facts[field] = value
        return refine(facts, message)
