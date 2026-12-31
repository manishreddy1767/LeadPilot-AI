import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError, field_validator


Identifier = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=512)]


class Submission(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    event_id: Identifier
    name: str | None = Field(None, max_length=200)
    email: str | None = Field(None, max_length=254)
    phone: str | None = Field(None, max_length=40)
    message: str | None = Field(None, max_length=10000)

    @field_validator("name", "email", "phone", "message")
    @classmethod
    def blank_to_none(cls, value):
        return value or None

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value):
        if value is None:
            return None
        if not re.fullmatch(r"[^@\s]+@[^@\s.]+(?:\.[^@\s.]+)+", value):
            raise ValueError("Invalid email")
        return value.lower()

    @field_validator("phone")
    @classmethod
    def normalize_phone(cls, value):
        if value is None:
            return None
        digits = re.sub(r"[\s().-]", "", value)
        if not re.fullmatch(r"\+?[1-9][0-9]{6,14}", digits):
            raise ValueError("Use a phone number with country code")
        return "+" + digits.lstrip("+")


class InstagramSubmission(Submission):
    sender_id: Identifier | None = None


class Sender(BaseModel):
    id: Identifier


class DirectMessage(BaseModel):
    mid: Identifier
    text: str | None = Field(None, max_length=10000)
    is_echo: bool = False


class Delivery(BaseModel):
    sender: Sender
    message: DirectMessage | None = None


class Entry(BaseModel):
    messaging: list[Delivery]


class InstagramBatch(BaseModel):
    object: Literal["instagram"]
    entry: list[Entry] = Field(min_length=1)

    def submissions(self):
        for entry in self.entry:
            for delivery in entry.messaging:
                message = delivery.message
                if message and not message.is_echo:
                    data = dict(event_id=message.mid, sender_id=delivery.sender.id, message=message.text)
                    # Only use a whole-message contact, never guess from prose.
                    if message.text and ("@" in message.text or message.text.strip().startswith("+")):
                        field = "email" if "@" in message.text else "phone"
                        try:
                            item = InstagramSubmission(**data, **{field: message.text})
                        except ValidationError:
                            item = InstagramSubmission(**data)
                    else:
                        item = InstagramSubmission(**data)
                    yield item
